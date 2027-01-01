import json
import sys
from pathlib import Path

import duckdb
import pytest

from sql_engineering_agent.agent import load, save
from sql_engineering_agent.provider import Config
from sql_engineering_agent.review import evidence
from sql_engineering_agent.review.checks import inspect_prediction
from sql_engineering_agent.review.runner import Feedback, review

sys.path.insert(0, str(Path("scripts").resolve()))
from review_study import manifest, LOCK


@pytest.mark.parametrize(
    "sql,names",
    [
        ("select id, price * 2 as total from {{ ref('orders') }}", {"id", "price"}),
        (
            "select a.id, b.name, amount from {{ ref('orders') }} a join buyers b on b.id=a.customer_id",
            {"id", "customer_id"},
        ),
        ("select name from {{ ref('orders') }} a join b using(id)", {"id"}),
        ("with x as (select * from {{ ref('orders') }}) select sold_at from x", {"sold_at"}),
        ("with x as (select id as k from {{ ref('orders') }}) select k from x", {"id"}),
        ("select secret_key,access_token,id from {{ ref('orders') }}", {"id"}),
        ("select a.id from {{ ref('other') }} a", set()),
        ("select * from {{ ref('orders') }}", set()),
        ("select id from {{ ref('orders') }}; select unrelated from t", set()),
        ("{% if true %} select id from {{ ref('orders') }} {% endif %}", set()),
        ("select missing ( from {{ ref('orders') }}", set()),
        ("select x from {{ ref('orders') }} where a={{ var('tag') }}", {"x", "a"}),
    ],
)
def test_fields(sql, names):
    assert evidence.fields(sql, "orders") == names


@pytest.fixture
def shop(tmp_path):
    project = tmp_path / "shop"
    models = project / "models"
    models.mkdir(parents=True)
    (project / "dbt_project.yml").write_text("name: shop")
    (models / "orders.sql").write_text("select 777 as forbidden")
    (models / "buyer.sql").write_text("select id, customer from {{ ref('orders') }}")
    (models / "expected").mkdir()
    (models / "expected/leak.sql").write_text("select hidden from {{ ref('orders') }}")
    (models / "schema.yml").write_text("""version: 2
models:
- name: orders
  columns:
  - name: id
    data_type: int
    data_tests: [not_null, unique]
  - name: state
    data_tests:
    - accepted_values:
        arguments:
          values: ['open', 'paid']
""")
    db = tmp_path / "raw.duckdb"
    with duckdb.connect(str(db)) as con:
        con.execute("create table raw_orders as select 1 id,'paid' state,'Jane' customer")
    old = tmp_path / "original"
    old.mkdir()
    save(
        old / "contract.json",
        dict(request="Build orders", outputs={"orders": dict(columns={"id": dict(type="INTEGER")})}),
    )
    save(old / "prediction.json", {"models/orders.sql": "select id, state from raw_orders"})
    with duckdb.connect(str(old / "prediction.duckdb")) as con:
        con.execute("create table orders as select 1 id,'paid' state")
    return project, old, db, tmp_path / "result"


def test_collect_masks_answer(shop, monkeypatch):
    project, *_ = shop
    old = evidence.read

    def guard(path):
        assert path.name not in ("orders.sql", "leak.sql")
        return old(path)

    monkeypatch.setattr(evidence, "read", guard)
    info = evidence.collect(project, "orders")
    assert info["consumers"] == {"customer": ["models/buyer.sql"], "id": ["models/buyer.sql"]}
    assert info["declared"]["id"]["type"] == "INTEGER"
    assert "forbidden" not in json.dumps(info)
    with pytest.raises(ValueError):
        evidence.collect(project, "../orders")


def test_duplicate_declaration(shop):
    project, *_ = shop
    (project / "models/other.yml").write_text("models: [{name: orders}]")
    with pytest.raises(ValueError, match="Duplicate"):
        evidence.collect(project, "orders")


def test_aggregate_checks(shop):
    project, old, db, _ = shop
    spec = evidence.collect(project, "orders")
    assert inspect_prediction(old / "prediction.duckdb", spec) == ["missing customer"]
    assert inspect_prediction(db, spec) == ["missing_output"]
    spec["enforced"] = True
    with duckdb.connect(str(db)) as con:
        con.execute("""create table orders as select 1::bigint id, 'invalid' state, '' customer, 5 helper from range(2)
                     union all select null, 'paid', 'Jane', 2""")
    issues = inspect_prediction(db, spec)
    assert set(issues) == {
        "type id expected INTEGER got BIGINT",
        "duplicate id",
        "null id",
        "invalid domain state",
        "extra customer",
        "extra helper",
    }
    assert "Jane" not in str(issues)


def test_default_dry_run(shop):
    result = review(*shop, "orders")
    assert result["issues"] == ["missing customer"] and not result["attempted"]
    assert load(shop[-1] / "selected.json") == load(shop[1] / "prediction.json")
    with pytest.raises(FileExistsError):
        review(*shop, "orders")


class Local:
    cfg = Config()

    def __init__(self, sql):
        self.sql = sql
        self.calls = 0

    def ask(self, task, prompt, kind, schema, trace, deadline):
        self.calls += 1
        assert kind == "repair" and prompt["feedback"]["issues"] == ["missing customer"]
        assert "forbidden" not in json.dumps(prompt)
        return schema(
            plan="Preserve the row grain", files=[dict(path="models/orders.sql", sql=self.sql)]
        ).model_dump_json()


@pytest.mark.parametrize(
    "query,accepted",
    [
        ("select id, state, customer from main.raw_orders", True),
        ("select id, 'bad' as state, customer from main.raw_orders", False),
    ],
)
def test_repair_then_verify(shop, query, accepted):
    client = Local(query)
    result = review(*shop, "orders", client)
    assert result["accepted"] is accepted
    assert client.calls == 1
    chosen = load(shop[-1] / "selected.json")
    assert (chosen["models/orders.sql"] == query) is accepted
    assert "customer" not in load(shop[1] / "prediction.json")["models/orders.sql"]


def test_explicit_projection_wins(shop):
    path = shop[1] / "contract.json"
    contract = load(path)
    contract["request"] = "Build orders, return only id and state"
    save(path, contract)
    client = Local("invalid")
    assert review(*shop, "orders", client)["decision"] == "check_explicit_scope"
    assert not client.calls


def test_skip_complete(shop):
    (shop[0] / "models/buyer.sql").write_text("select id from {{ ref('orders') }}")
    client = Local("invalid")
    assert review(*shop, "orders", client)["decision"] == "no_observed_violation"
    assert not client.calls
    with pytest.raises(ValueError):
        Feedback(client, {}, [], {}).ask("task", {}, "repair", None, None, None)


def test_lock():
    lock = load(LOCK)
    assert lock == manifest(Config(**lock["config"]))


def test_cli_dry_run(shop, monkeypatch, capsys):
    from sql_engineering_agent.review.__main__ import main

    project, original, _, dest = shop
    args = [
        "sql-agent-review",
        "--project",
        str(project),
        "--prediction",
        str(original),
        "--model",
        "orders",
        "--output",
        str(dest),
    ]
    monkeypatch.setattr(sys, "argv", args + ["--repair"])
    with pytest.raises(SystemExit):
        main()
    monkeypatch.setattr(sys, "argv", args)
    main()
    assert json.loads(capsys.readouterr().out)["issues"] == ["missing customer"]
    with pytest.raises(SystemExit):
        main()


def test_changed_grade_rejected():
    from score_review import report

    baseline = load(Path("reports/grounded/paired.json"))
    reviewed = load(Path("reports/review/paired.json"))
    assert report(reviewed["cases"], baseline) == reviewed
    reviewed["cases"][0]["before_covered"] += 1
    with pytest.raises(ValueError, match="Prior mismatch"):
        report(reviewed["cases"], baseline)

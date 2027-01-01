import json
import sys
from pathlib import Path

import duckdb
import pytest

from sql_engineering_agent.agent import load
from sql_engineering_agent.planning import __main__ as cli
from sql_engineering_agent.planning.generate import OneShot, enrich, requirements
from sql_engineering_agent.planning.types import declared_types, plan, preserved, rewrite
from sql_engineering_agent.provider import Config
from sql_engineering_agent.repository import connect

sys.path.insert(0, str(Path("scripts").resolve()))
import planning_trial as trial
from score_planning import expense, report, validate


@pytest.fixture
def shop(tmp_path):
    root = tmp_path / "shop"
    models = root / "models"
    models.mkdir(parents=True)
    (root / "dbt_project.yml").write_text("name: example")
    (models / "schema.yml").write_text("""version: 2
models:
  - name: orders
    columns:
      - name: id
        data_type: int
        data_tests: [not_null, unique]
      - name: state
        tests:
          - accepted_values:
              values: [sold, shipped]
""")
    (models / "orders.sql").write_text("select 'answer_body' as secret")
    (models / "summary.sql").write_text("select id, total from {{ ref('orders') }}")
    (root / "tests").mkdir()
    (root / "tests" / "amount.sql").write_text("select id from {{ ref('orders') }} where fee > total")
    db = tmp_path / "db.duckdb"
    with duckdb.connect(str(db)) as c:
        c.execute("create table raw_orders as select 1::bigint id, 'sold' state, 30 total, 1 fee")
        c.execute("create table orders as select 'hidden' as answer_body")
        c.execute("create view wrong as select * from orders")
    return root, db, tmp_path / "output"


def test_preview(shop, capsys):
    project, db, out = shop
    cli.main(["--project", str(project), "--model", "orders"])
    result = json.loads(capsys.readouterr().out)
    info = result["requirements"]
    assert info["consumed"] == ["fee", "id", "total"]
    assert info["additional"] == ["fee", "total"]
    assert info["tests"]["state"]["accepted_values"] == ["sold", "shipped"]
    assert result["types"] == {"id": "INTEGER"}
    assert "answer_body" not in json.dumps(result)
    assert not out.exists()
    with pytest.raises(ValueError, match="Declare"):
        cli.documentation(project, "other")
    with pytest.raises(SystemExit):
        cli.main(["--project", str(project), "--model", "orders", "--generate"])


def test_enforced_and_strict(shop):
    root, _, _ = shop
    strict = requirements(root, "orders", "Return only documented columns")
    assert strict["conflicts"] == ["fee", "total"] and not strict["additional"]
    file = root / "models/schema.yml"
    file.write_text(
        file.read_text().replace(
            "    columns:", "    config: {contract: {enforced: true}}\n    columns:"
        )
    )
    assert requirements(root, "orders", "Build orders")["enforced"]
    assert requirements(root, "orders", "Build orders")["conflicts"] == ["fee", "total"]
    prompt = {
        "context": {"output_contract": {"orders": {"exact_projection": {"id": []}}}, "requirements": ""}
    }
    enrich(prompt, strict, "orders")
    assert "exact_projection" in prompt["context"]["output_contract"]["orders"]


def test_control_and_refuse_repair():
    class Client:
        cfg = Config()

        @staticmethod
        def ask(task, prompt, *args):
            return prompt

    wrapped = OneShot(Client(), "orders", None)
    assert wrapped.cfg.repairs == 0 and Client.cfg.repairs == 3
    assert wrapped.ask("orders", {}, "generate", None, None, None) == {}
    with pytest.raises(ValueError):
        wrapped.ask("orders", {}, "repair", None, None, None)


@pytest.mark.parametrize(
    "inputs",
    [[], ["orders"], ["ORDERS"], ["raw_orders", "raw_ORDERS"], ["wrong"], ["unlisted"], ["x; drop"]],
)
def test_stage_rejects_unsafe_or_ambiguous_inputs(shop, inputs):
    project, db, out = shop
    with pytest.raises(ValueError):
        cli.stage(out, db, inputs, cli.documentation(project, "orders"), "Build it")


def test_local_end_to_end(shop, monkeypatch):
    project, db, out = shop
    calls = []

    class Fake:
        cfg = Config()

        def ask(self, task, prompt, kind, schema, trace, deadline):
            calls.append(kind)
            assert "answer_body" not in json.dumps(prompt)
            ctx = prompt["context"]
            assert ctx["public_requirements"]["additional"] == ["fee", "total"]
            assert ctx["public_requirements"]["tests"]["id"] == {"not_null": True, "unique": True}
            assert "documented_subset" in ctx["output_contract"]["orders"]
            return json.dumps(
                dict(
                    plan="preserve all fields",
                    files=[
                        dict(
                            path="models/orders.sql",
                            sql="{{ config(materialized='table') }}\nselect id, state, total, fee from main.raw_orders",
                        )
                    ],
                )
            )

    monkeypatch.setattr(cli, "configuration", lambda: (Config(), "offline"))
    monkeypatch.setattr(cli, "Gemini", lambda *args: Fake())
    monkeypatch.setattr(cli, "Ledger", lambda *args: None)
    argv = [
        "--project",
        str(project),
        "--model",
        "orders",
        "--generate",
        "--input",
        "raw_orders",
        "--database",
        str(db),
        "--objective",
        "Build orders",
        "--output",
        str(out),
    ]
    cli.main(argv)
    assert calls == ["generate"]
    assert load(out / "checks.json")["types"]["accepted"]
    assert 'cast("id" as INTEGER)' in load(out / "selected.json")["models/orders.sql"]
    assert not (out / "task/project/models/orders.sql").exists()
    with connect(out / "task/inputs.duckdb") as c:
        assert c.execute("show tables").fetchall() == [("raw_orders",)]
    with connect(db) as c:
        assert c.execute("select * from orders").fetchone() == ("hidden",)
    with pytest.raises(SystemExit):
        cli.main(argv)


@pytest.mark.parametrize(
    "value,typ,allowed",
    [
        ("121::bigint", "INTEGER", True),
        ("2147483648::bigint", "INTEGER", False),
        ("'01'", "INTEGER", False),
        ("'bad'", "DATE", False),
        ("NULL::BIGINT", "INTEGER", False),
        ("1.234::decimal(7,3)", "DECIMAL(7,2)", False),
        ("3.50::decimal(8,2)", "DECIMAL(7,2)", True),
        ("timestamp '2026-01-01 00:00:00'", "DATE", True),
        ("timestamp '2026-01-01 00:00:01'", "DATE", False),
        ("1", "BIGINT); drop table orders; --", False),
        ("[1,2]", "VARCHAR", False),
    ],
)
def test_cast_guard(value, typ, allowed):
    with duckdb.connect() as db:
        db.execute(f"create table orders as select {value} as field union all select null")
        casts, skipped = plan(db, "orders", {"field": typ, "missing": "VARCHAR"})
        assert ("field" in casts) == allowed
        assert ("field" in skipped) != allowed
        assert db.execute("select count(*) from orders").fetchone() == (2,)


def test_preserve_all_rows(tmp_path):
    old, new = tmp_path / "old.duckdb", tmp_path / "new.duckdb"
    for db, typ in ((old, "BIGINT"), (new, "INTEGER")):
        with duckdb.connect(str(db)) as c:
            c.execute(f"create table orders(id {typ}, amount int)")
            c.execute("insert into orders values(1,3),(2,null),(1,3)")
    casts = {"id": {"from": "BIGINT", "to": "INTEGER"}}
    assert preserved(old, new, "orders", casts)
    with duckdb.connect(str(new)) as c:
        c.execute("delete from orders")
        c.execute("insert into orders values(1,3),(2,null),(2,null)")
    assert not preserved(old, new, "orders", casts)
    with duckdb.connect(str(new)) as c:
        c.execute("alter table orders add column extra int")
    assert not preserved(old, new, "orders", casts)


def test_rewrite_boundaries(shop):
    project, _, _ = shop
    assert declared_types(project, "orders") == {"id": "INTEGER"}
    for query in ("delete from x", "select * from {{ ref('x') }}", "select 1;select 2"):
        with pytest.raises(ValueError):
            rewrite(query, {"id": {"to": "BIGINT"}})
    with pytest.raises(ValueError):
        rewrite("select 1", {})


def test_charge_retries_and_exclude_archived_repairs(tmp_path):
    events = [
        dict(kind="generate", event="model_requested"),
        dict(kind="generate", event="model_completed", error="timeout"),
        dict(kind="generate", event="model_requested"),
        dict(kind="generate", event="model_completed", input=2, output=3, cost=0.01),
        dict(kind="repair", event="model_requested"),
    ]
    (tmp_path / "trace.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    (tmp_path / "checkpoint.json").write_text(json.dumps(dict(history=[dict(elapsed_seconds=12)])))
    assert expense(tmp_path, True) == dict(requests=2, tokens=5, usd=0.01, seconds=12)


def test_trial_frozen_and_reports_reject_missing_cases():
    trial.verify(Config(**load(trial.generation.LOCK)["config"]))
    dev = {e["repo"] for _, e, _, _ in trial.cases("dev")}
    fresh = list(trial.cases("holdout"))
    assert len(fresh) == 35 and not dev & {e["repo"] for _, e, _, _ in fresh}
    with pytest.raises(ValueError, match="cohort"):
        report("holdout", [])
    saved = load(Path("reports/planning/dev.json"))
    assert saved == report("dev", saved["cases"])
    row = next(x["D"] for x in saved["cases"] if x["D"]["strict"])
    row["changed_files"] = []
    with pytest.raises(ValueError, match="evidence"):
        validate(row, "orders")


@pytest.mark.parametrize("field", ["tokens", "strict", "requests", "seconds"])
def test_offline_report_rejects_unearned_changes(field):
    rows = load(Path("reports/planning/dev.json"))["cases"]
    same = next(x for x in rows if x["D"]["decision"] == "unchanged" and x["D"]["strict"])
    same["D"][field] = False if field == "strict" else 0
    with pytest.raises(ValueError):
        report("dev", rows)


def test_refuse_type_only_projection_change():
    rows = load(Path("reports/planning/dev.json"))["cases"]
    edit = next(x["D"] for x in rows if x["D"]["decision"] == "verified")
    edit["declared"] = 0
    with pytest.raises(ValueError, match="projection"):
        report("dev", rows)


def test_generalization_risk_of_width_rule(tmp_path):
    from check_narrowing import narrow

    db = tmp_path / "inputs.duckdb"
    with duckdb.connect(str(db)) as conn:
        conn.execute(
            "create view orders as select 2::BIGINT id, 3::BIGINT total, 3000000000::BIGINT amount"
        )
    assert narrow(db, "orders", {"id": "BIGINT"}) == ["total"]
    with connect(db) as conn:
        assert [str(x[1]) for x in conn.execute("select * from orders").description] == [
            "BIGINT",
            "INTEGER",
            "BIGINT",
        ]


def test_explorer_escapes_task_names():
    from planning_report import render

    html = render({"name": "</script><script>alert(1)</script>&"})
    assert "</script><script>alert" not in html
    assert "__CASES__" not in html

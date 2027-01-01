import json
import sys
from pathlib import Path

import duckdb
import pytest

from sql_engineering_agent.agent import load
from sql_engineering_agent.contracts import build_contract, plan_context, validate_outputs
from sql_engineering_agent.cli import main
from sql_engineering_agent.grounding import stage_source, guide, reconcile, date_formats
from sql_engineering_agent.provider import Config
from sql_engineering_agent.repository import Catalog, inspect_repo

sys.path.insert(0, str(Path("scripts").resolve()))
from grounded_study import release, FREEZE, verify_task
from check_freeze import verify


@pytest.fixture
def warehouse(tmp_path):
    p = tmp_path / "project"
    (p / "models").mkdir(parents=True)
    (p / "dbt_project.yml").write_text("name: billing")
    (p / "models/schema.yml").write_text("""version: 2
models:
- name: stg_orders
  columns:
  - name: order_id
    data_type: INTEGER
""")
    db = tmp_path / "inputs.duckdb"
    with duckdb.connect(str(db)) as con:
        con.execute("""create table raw_orders as select 1 order_id, 10 amount,
             '20/05/2026' "Order Date", '02/01/2026' ambiguous_date,
             'not a date' invalid_date, null::varchar blank_date""")
    return p, db


def plan(warehouse, request="Build stg_orders", enforced=False):
    root, db = warehouse
    repo = inspect_repo(root)
    schema = Catalog().load(db)
    contract = build_contract(root, repo, request, schema)
    contract["outputs"]["stg_orders"]["enforced"] = enforced
    reconcile(contract, schema, db)
    ctx = plan_context(root, repo, schema, contract, {}, False, 20000)
    return contract, guide(ctx, contract, 20000)


def test_grounded_release():
    lock = load(FREEZE)
    assert release(Config(**lock["config"])) == lock
    verify()


def test_context_protects_raw_values_and_target(warehouse):
    _, db = warehouse
    with duckdb.connect(str(db)) as con:
        con.execute("create table stg_orders as select '03/27/2023' hidden_date")
    contract, ctx = plan(warehouse)
    assert "documented_subset" in ctx["output_contract"]["stg_orders"]
    assert "amount" in ctx["staging"]["stg_orders"]["unmapped_inputs"]
    assert ctx["date_formats"] == {
        "main.raw_orders.Order Date": ["%d/%m/%Y"],
        "main.raw_orders.ambiguous_date": ["%d/%m/%Y", "%m/%d/%Y"],
    }
    assert "hidden_date" not in json.dumps(ctx)
    assert "20/05/2026" not in json.dumps(contract)
    assert "20/05/2026" not in json.dumps(ctx)


@pytest.mark.parametrize(
    "suffix",
    [
        "return only order_id",
        "only listed fields",
        "omit amount",
        "exact output order_id",
        "exclude amounts",
    ],
)
def test_narrow_request(warehouse, suffix):
    contract, ctx = plan(warehouse, "Build stg_orders " + suffix)
    assert contract["outputs"]["stg_orders"]["projection_mode"] == "exact"
    assert "exact_projection" in ctx["output_contract"]["stg_orders"]


def test_declared_contract_wins(warehouse):
    assert plan(warehouse, enforced=True)[0]["outputs"]["stg_orders"]["projection_mode"] == "exact"


def test_no_inferred_projection_with_credentials(warehouse):
    with duckdb.connect(str(warehouse[1])) as c:
        c.execute("alter table raw_orders add column api_token varchar")
    assert not plan(warehouse)[0]["evidence"]["staging"]


def test_ambiguous_or_foreign_relation():
    assert stage_source("stg_orders", ["raw_orders", "crm.orders"]) is None
    assert stage_source("orders", ["raw_orders"]) is None
    assert (
        stage_source("stg_crm__orders", ["main.orders", "main.raw_crm__orders"])
        == "main.raw_crm__orders"
    )
    assert stage_source("stg_crm__orders", ["main.orders"]) == "main.orders"
    assert stage_source("stg_products", ["main.orders"]) is None


def test_validation(warehouse):
    contract, _ = plan(warehouse)
    db = warehouse[1]
    steps = [dict(command="run", nodes={"model.billing.stg_orders": "success"})]
    with duckdb.connect(str(db)) as c:
        c.execute("create table stg_orders as select order_id from raw_orders")
    assert any("subset" in i for i in validate_outputs(db, contract, steps, "billing"))
    with duckdb.connect(str(db)) as c:
        c.execute("create or replace table stg_orders as select * from raw_orders")
    assert not validate_outputs(db, contract, steps, "billing")


def test_cli_preview(warehouse, capsys):
    root, db = warehouse
    main(
        [
            "contract",
            "--grounded",
            "--project",
            str(root),
            "--database",
            str(db),
            "--objective",
            "Build stg_orders",
        ]
    )
    obj = json.loads(capsys.readouterr().out)
    assert obj["evidence"]["staging"]["stg_orders"]["input_width"] == 6


def test_views_not_profiled(warehouse):
    with duckdb.connect(str(warehouse[1])) as c:
        c.execute("create view recent as select * from raw_orders")
    assert not date_formats(warehouse[1], {"main.recent": {"columns": {"Order Date": "VARCHAR"}}})


def test_refuse_extra_files(warehouse):
    from check_freeze import digest

    task = warehouse[0].parent
    objective = task / "objective.json"
    objective.write_text('"build stg_orders"')
    entry = dict(objective_hash=digest(objective), deps=["raw_orders"])
    verify_task(entry, task)
    (warehouse[0] / "models/stg_orders.sql").write_text("select 1")
    with pytest.raises(ValueError, match="project file"):
        verify_task(entry, task)


def test_paired_uses_repository_and_task():
    from score_grounded import paired

    common = dict(task="stg_users", expected=2, reference_rows=10)
    before = [dict(common, repo="alpha", strict=True), dict(common, repo="beta", strict=False)]
    after = [dict(common, repo="alpha", strict=False), dict(common, repo="beta", strict=True)]
    result = paired(before, after)
    assert result["fixed"] == ["beta/stg_users"]
    assert result["lost"] == ["alpha/stg_users"]
    with pytest.raises(ValueError, match="cohorts"):
        paired(before, after[::-1])
    after[0]["reference_rows"] = 11
    with pytest.raises(ValueError, match="Reference"):
        paired(before, after)


def test_transfer_inventory_and_literal_adapter():
    import transfer_study as transfer
    from check_freeze import digest

    lock = load(transfer.LOCK)
    assert lock["runner"] == digest(Path(transfer.__file__))
    assert lock["release"] == digest(FREEZE)
    assert lock["revisions"] == transfer.REVISIONS
    assert len(lock["cases"]) == 17
    for e in lock["cases"]:
        assert e["name"] not in e["deps"]
    sql = transfer.translate("""select {{ cents_to_dollars('price') }},
        {{ dbt.date_trunc('day', 'ts') }},
        {{ dbt_utils.generate_surrogate_key(['a', 'b']) }}
        from (select 129 as price,timestamp '2026-05-01 11:59:02' ts, 'x' a, 'y' b)""")
    with duckdb.connect() as c:
        row = c.execute(sql).fetchone()
        assert str(row[0]) == "1.29" and str(row[1]) == "2026-05-01"
        assert row[2] == c.execute("select md5('x-y')").fetchone()[0]


def test_end_to_end_selective_repair(warehouse, tmp_path):
    from sql_engineering_agent.agent import solve

    class Client:
        cfg = Config()

        def ask(self, task, prompt, kind, schema, trace, deadline):
            assert "documented_subset" in prompt["context"]["output_contract"]["stg_orders"]
            sql = "select order_id from main.raw_orders"
            if kind == "repair":
                assert "documented subset" in prompt["feedback"]["detail"]
                sql = "select * from main.raw_orders"
            return schema(
                plan="Reuse source", files=[dict(path="models/stg_orders.sql", sql=sql)]
            ).model_dump_json()

    project, db = warehouse
    run = tmp_path / "grounded"
    result = solve("offline", "order", "Build stg_orders", project, db, run, "grounded", Client())
    assert result["status"] == "passed"
    assert result["errors"] == ["contract"] and result["best"] == 1
    assert (run / "first.duckdb").exists()
    assert not (project / "models/stg_orders.sql").exists()

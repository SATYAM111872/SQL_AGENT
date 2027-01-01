import duckdb
import pytest

from sql_engineering_agent.agent import load, solve
from sql_engineering_agent.contracts import (
    build_contract,
    plan_context,
    recover_metadata,
    validate_outputs,
)
from sql_engineering_agent.evaluation import DEMO, FIXTURE, Mock
from sql_engineering_agent.repository import inspect_repo


@pytest.fixture
def contract(tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "dbt_project.yml").write_text("name: sample")
    (tmp_path / "models/order.sql").write_text("select 1 as id")
    (tmp_path / "models/schema.yml").write_text("""version: 2
models:
  - name: totals
    description: One row per customer, including only completed orders.
    tests:
      - dbt_utils.unique_combination_of_columns:
          combination_of_columns: [id, day]
    columns:
      - name: id
        data_type: BIGINT
        tests:
          - not_null
          - relationships:
              to: ref('order')
              field: id
      - name: day
      - name: amount
        description: Total gross revenue.
""")
    repo = inspect_repo(tmp_path)
    return build_contract(tmp_path, repo, "Build totals with unique customer and day"), repo


def test_requirements(contract, tmp_path):
    plan, repo = contract
    target = plan["outputs"]["totals"]
    assert target["join_keys"] == [["id", "ref('order')", "id"]]
    assert target["unique_keys"] == [["id", "day"]]
    assert all(target[x] for x in ("duplicates", "grain", "aggregation", "filters"))
    data = plan_context(
        tmp_path,
        repo,
        {"relations": {"main.totals": {"columns": {"leak": "VARCHAR"}}}},
        plan,
        {},
        True,
        30000,
    )
    assert "leak" not in str(data)
    assert data["output_contract"]["totals"]["exact_projection"]["id"][0] == "BIGINT"
    assert "order" in data["dependency_plan"]


def test_output_rules(contract, tmp_path):
    plan, _ = contract
    db = tmp_path / "out.duckdb"
    with duckdb.connect(str(db)) as c:
        c.execute(
            "create table totals as select * from (values (1,2,1),(1,2,2),(null,2,3)) t(id,day,other)"
        )
    steps = [dict(command="run", nodes={"model.sample.totals": "success"})]
    issues = validate_outputs(db, plan, steps, "sample")
    assert all(
        any(term in issue for issue in issues)
        for term in ["missing", "unexpected", "BIGINT", "duplicate", "null"]
    )
    assert "not materialized" in validate_outputs(db, plan, steps, "vendor")[0]
    with duckdb.connect(str(db)) as c:
        c.execute("create or replace table totals as select 1::bigint id, 2 as day, 3 as amount")
    assert not validate_outputs(db, plan, steps, "sample")


def test_recover_trailing_refs(contract, tmp_path):
    p = tmp_path / "models/schema.yml"
    p.write_text(p.read_text() + "  refs:\n    - name: orders\n")
    recover_metadata(tmp_path)
    assert "orders" in inspect_repo(tmp_path)["documented_refs"]


def test_selective_repair(tmp_path):
    db = tmp_path / "test.duckdb"
    with duckdb.connect(str(db)) as c:
        c.execute("create table sales(customer_id int,amount int)")
        c.execute("insert into sales values (1,3)")
    folder = tmp_path / "result"
    result = solve("id", "shop", DEMO, FIXTURE, db, folder, "v9", Mock())
    assert result["status"] == "passed"
    assert len(result["history"]) == 2
    assert load(folder / "contract.json")["outputs"]["totals"]
    assert result["history"][0]["error"] == "missing_column"
    assert not result["history"][1]["issues"]


def test_fresh_isolation(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("scripts")
    import fresh_tasks as fresh

    source = tmp_path / "fixture"
    monkeypatch.setattr(fresh, "ROOT", tmp_path / "study")
    monkeypatch.setattr(fresh, "SOURCE", source)
    (source / "models").mkdir(parents=True)
    (source / "seeds").mkdir()
    (source / "dbt_project.yml").write_text("name: demo\nversion: '1.0'\nconfig-version: 2\n")
    (source / "seeds/input_data.csv").write_text("id\n1\n2\n")
    (source / "models/a.sql").write_text("select id from {{ ref('input_data') }}")
    (source / "models/b.sql").write_text("select count(*) as num from {{ ref('a') }}")
    fresh.build_inputs()
    assert not list((fresh.ROOT / "tasks/a").rglob("*.sql"))
    assert [p.name for p in (fresh.ROOT / "tasks/b").rglob("*.sql")] == ["a.sql"]
    with fresh.connect(fresh.ROOT / "inputs.duckdb") as c:
        assert c.execute("show tables").fetchall() == [("input_data",)]
    import shutil

    shutil.copyfile(fresh.ROOT / "reference/inputs.duckdb", tmp_path / "candidate.duckdb")
    assert fresh.assess_fresh(
        tmp_path / "candidate.duckdb", fresh.ROOT / "reference/inputs.duckdb", "b", True
    )["full_match"]

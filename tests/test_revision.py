from pathlib import Path
import duckdb
import pytest
from sql_engineering_agent.repository import workspace, inspect_repo
from sql_engineering_agent.execution import dbt, Proposal, Edit, patch
from sql_engineering_agent.provider import SYSTEM
from sql_engineering_agent.agent import bounded_context
from sql_engineering_agent.dependencies import resolve
from sql_engineering_agent.compat import prepare
import importlib.util


def test_row_associations(tmp_path):
    spec = importlib.util.spec_from_file_location("postrun", Path("scripts/independent_check.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    a, b = tmp_path / "a.db", tmp_path / "b.db"
    for f in [a, b]:
        with duckdb.connect(str(f)) as c:
            c.execute("create table t as select * from (values (1,2),(3,4)) v(i,j)")
    assert mod.matches(a, b, ["t"])
    with duckdb.connect(str(b)) as c:
        c.execute("update t set j=6-j")
    assert mod.matches(a, b, ["t"]) is False
    with duckdb.connect(str(a)) as c:
        c.execute("drop table t")
    assert mod.matches(a, b, ["t"]) is False


def test_prompt_paths_and_suggestions(tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "dbt_project.yml").write_text("name: demo")
    (tmp_path / "models/items.sql").write_text("select 1")
    repo = inspect_repo(tmp_path)
    data = bounded_context(repo, tmp_path, {"relations": {}}, "v1", 400)
    assert data["allowed_local_refs"]["items"] == "models/items.sql"
    assert "ref('package','model')" in SYSTEM
    with pytest.raises(ValueError, match="items"):
        resolve("ref", ("item",), repo, {"items"})
    with pytest.raises(ValueError, match="redirect"):
        patch(
            tmp_path,
            Proposal(
                plan="add",
                files=[
                    Edit(
                        path="models/q.sql",
                        sql="{{ config(materialized='table',alias='items') }} select 2",
                    )
                ],
            ),
            repo,
        )


def test_warehouse_duplicate(tmp_path):
    models = tmp_path / "models"
    models.mkdir()
    (models / "a.yml").write_text("sources: [{name: main, tables: [{name: raw}]}]")
    old = models / "b.yml"
    old.write_text("sources: [{name: main, database: obsolete, tables: [{name: raw},{name: other}]}]")
    prepare(tmp_path)
    assert "raw" not in old.read_text() and "other" in old.read_text()


def test_missing_utils_tests_really_fail(tmp_path):
    src = tmp_path / "input"
    models = src / "models"
    models.mkdir(parents=True)
    (src / "dbt_project.yml").write_text("name: shop\nversion: '1.0'\nconfig-version: 2\n")
    (models / "sample.sql").write_text(
        "select x, {{ dbt_utils.generate_surrogate_key(['x']) }} as id from (values (1),(1)) as t(x)"
    )
    (models / "schema.yml").write_text("""version: 2
models:
  - name: sample
    tests:
      - dbt_utils.unique_combination_of_columns:
          combination_of_columns: [x]
      - dbt_utils.expression_is_true:
          expression: "x < 0"
    columns:
      - name: x
        tests:
          - accepted_range:
              min_value: 2
          - length:
              len: 2
""")
    db = src / "in.duckdb"
    with duckdb.connect(str(db)):
        pass
    work = tmp_path / "work"
    workspace(src, work, db)
    steps = dbt(work, ["compile", "run", "test"], ["sample"], 90)
    assert [s["code"] for s in steps] == [0, 0, 1]
    assert list(steps[-1]["nodes"].values()).count("fail") == 4

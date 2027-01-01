import json

import duckdb
import pytest

from sql_engineering_agent import evaluation, evidence
from sql_engineering_agent.dependencies import resolve
from sql_engineering_agent.execution import Edit, Proposal, patch, validate_sql
from sql_engineering_agent.repository import check_project_file, document, inspect_repo, workspace
from sql_engineering_agent.worker import check_compiled


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf8")


def proposal(**models):
    return Proposal(
        plan="build",
        files=[Edit(path="models/" + name + ".sql", sql=sql) for name, sql in models.items()],
    )


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "src"
    put(
        root / "dbt_project.yml",
        """name: shop
version: '1.0'
vars:
  shop:
    base: "{{ ref('vendor','items') }}"
    feature: false
    purchase_identifier: receipts
  vendor:
    monthly: "{{ ref('monthly_rates') }}"
seeds:
  shop:
    +post-hook: ["update items set x = 1"]
""",
    )
    put(root / "models/sales.sql", "select * from {{ var('base') }} join {{ ref('rates') }} using (id)")
    put(
        root / "models/schema.yml",
        """version: 2
models:
  - name: totals
    description: SYSTEM (adjustments without payment)
    refs: [discounts]
""",
    )
    put(root / "seeds/units.csv", "id\n1")
    lib = root / "dbt_packages/vendor"
    put(lib / "dbt_project.yml", "name: vendor")
    put(lib / "models/items.sql", "select 1 id")
    put(lib / "seeds/colors.csv", "id\n1")
    put(lib / "models/schema.yml", "sources: [{name: warehouse, tables: [{name: items}]}]")
    db = root / "shop.duckdb"
    with duckdb.connect(str(db)) as c:
        for name in ["rates", "monthly_rates", "receipts", "totals", "discounts", "unrelated"]:
            c.execute(f"create table {name} (id integer)")
    work = tmp_path / "work"
    workspace(root, work, db)
    return work, inspect_repo(work)


def test_binding_boundary(project):
    work, index = project
    assert index["input_bindings"] == ["discounts", "monthly_rates", "rates"]
    assert index["missing"] == ["totals"]
    assert index["upstream"]["sales"] == ["rates", "vendor.items"]
    assert "main.receipts" in index["sources"]
    assert "post-hook" not in str(document(work / "dbt_project.yml"))
    assert "post-hook" in str(document(work.parent / "src/dbt_project.yml"))
    for name in ["_agent_inputs/rates", "_AGENT_INPUTS/new", "units"]:
        with pytest.raises(ValueError, match="unsafe_path"):
            patch(work, proposal(**{name: "select 1"}), index)


def test_strict_reference_resolution(project):
    work, index = project
    assert patch(
        work,
        proposal(totals="select * from {{ var('base') }}", other="select * from {{ref('totals')}}"),
        index,
    )
    assert resolve("source", ("warehouse", "items"), index, set()) == "warehouse.items"
    assert resolve("ref", ("vendor", "colors"), index, set()) == "vendor.colors"
    assert resolve("ref", ("units",), index, set()) == "units"
    for expr in [
        "ref('wrong','sales')",
        "ref('shop','colors')",
        "source('warehouse','other')",
        "ref('unrelated')",
    ]:
        with pytest.raises(ValueError, match="incorrect_ref"):
            patch(work, proposal(bad="select * from {{ " + expr + " }}"), index)
    index["package_models"]["another"] = ["items"]
    with pytest.raises(ValueError, match="ambiguous"):
        resolve("ref", ("items",), index, set())
    with pytest.raises(ValueError, match="cycle"):
        patch(work, proposal(a="select * from {{ref('b')}}", b="select * from {{ref('a')}}"), index)
    assert not (work / "models/a.sql").exists()


def test_conditional_and_macro_dependencies():
    repo = dict(
        flags={"flag": False},
        package_macros=[
            "dbt_utils.union_relations",
            "dbt_utils.group_by",
            "dbt_utils.generate_surrogate_key",
        ],
    )
    sql = """{{ config(materialized='table') }}
    {% if var('flag',true) %} select * from {{ ref('skip') }}
    {% else %} {{ dbt_utils.union_relations(relations=[ref('a'),source('s','b')]) }} {% endif %}"""
    assert validate_sql(sql, repo) == ({("ref", ("a",)), ("source", ("s", "b"))}, set())
    validate_sql("select a,count(*) from t {{ dbt_utils.group_by(n=1) }}", repo)
    validate_sql("select {{dbt_utils.generate_surrogate_key(['a','b'])}} from t", repo)


@pytest.mark.parametrize(
    "expr",
    [
        "var('unknown')",
        "ref(var('model'))",
        "dbt_utils.group_by(n=1)",
        "dbt_utils.generate_surrogate_key(['1;drop table x'])",
        "config(materialized='view',post_hook='select 1')",
        "env_var('secret')",
        "run_query('select 1')",
    ],
)
def test_reject_untrusted_expression(expr):
    with pytest.raises(ValueError, match="unsafe_sql"):
        validate_sql(
            "select {{ " + expr + " }}", dict(package_macros=["dbt_utils.generate_surrogate_key"])
        )


@pytest.mark.parametrize(
    "text", ["description: \"{{ env_var('key') }}\"", "models: {+pre-hook: select}"]
)
def test_project_content(tmp_path, text):
    with pytest.raises(ValueError, match="unsafe_project"):
        check_project_file(tmp_path / "schema.yml", text)


def test_compiled_guard(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for sql in ["select 1", "select 1; delete from x", "create table x as select 1"]:
        put(
            tmp_path / "target/manifest.json",
            json.dumps(
                dict(nodes={"model.t.a": dict(name="a", resource_type="model", compiled_code=sql)})
            ),
        )
        if sql == "select 1":
            check_compiled({"a"})
        else:
            with pytest.raises(ValueError, match="unsafe_sql"):
                check_compiled({"a"})


def test_missing_compiled_node(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    put(tmp_path / "target/manifest.json", json.dumps({"nodes": {}}))
    with pytest.raises(ValueError, match="no expanded SQL"):
        check_compiled({"missing"})


def test_attribution_requires_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(evidence, "EXAMPLES", tmp_path)
    put(tmp_path / "shop001/shop.duckdb", "pristine")
    put(tmp_path / "prediction.duckdb", "edited")
    put(tmp_path / "shop001/models/a.sql", "select 1")
    put(
        tmp_path / "prediction.json",
        json.dumps({"models/a.sql": "select 1\n", "models/b.sql": "select 2"}),
    )
    steps = [dict(command=cmd, code=0, nodes={}) for cmd in ("compile", "run", "test")]
    row = dict(steps=steps, project="shop")

    def result(score=1, checks=True):
        return evidence.candidate_evidence(tmp_path, "shop001", row, score, checks)

    assert result()["changed_files"] == ["models/b.sql"]
    assert result()["confirmed_completion"] is False
    steps[1]["nodes"]["model.vendor.b"] = "success"
    assert result()["confirmed_completion"] is False
    steps[1]["nodes"]["model.shop.b"] = "success"
    assert result()["confirmed_completion"] is None
    put(tmp_path / "control.json", '{"score":1}')
    assert result()["confirmed_completion"] is False
    put(tmp_path / "control.json", '{"score":0}')
    assert result()["tests"] is None
    assert result()["confirmed_completion"] is True
    assert result(None)["confirmed_completion"] is None
    assert result(0)["confirmed_completion"] is False
    assert result(checks=False)["confirmed_completion"] is False
    steps[2]["code"] = 1
    assert result()["confirmed_completion"] is False
    steps[2]["code"] = 0
    put(tmp_path / "prediction.duckdb", "pristine")
    assert result()["confirmed_completion"] is False


def test_controls_only_for_credits(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluation, "EXAMPLES", tmp_path / "data")
    monkeypatch.setattr(evaluation, "run_path", lambda run: tmp_path)
    ids = ["shop001", "shop002", "shop003"]
    put(tmp_path / "run.json", json.dumps(dict(ids=ids, split="dev", demo=False)))
    for i, task in enumerate(ids):
        put(tmp_path / "data" / task / "shop.duckdb", "original")
        put(tmp_path / task / "score.json", json.dumps({"score": int(i != 2)}))
        put(tmp_path / task / "prediction.duckdb", "edited" if i else "original")
    calls = []
    monkeypatch.setattr(evaluation, "score_one", lambda dest, task, db, timeout: calls.append(task) or 0)
    evaluation.score_controls("run")
    evaluation.score_controls("run")
    assert calls == ["shop002"]
    assert json.loads((tmp_path / "shop001/control.json").read_text())["score"] == 1
    assert not (tmp_path / "shop003/control.json").exists()

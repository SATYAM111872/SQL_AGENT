import sys
import hashlib
from pathlib import Path
from collections import Counter

import duckdb
import pytest

sys.path.insert(0, str(Path("scripts").resolve()))
import public_models as study
from fetch_public import checked_write
from repair_probe import preflight
from score_probe import initial_match
from score_public import compare, reference_sql
from sql_engineering_agent.agent import load
from sql_engineering_agent.provider import Config


def test_release_manifest():
    lock = load(study.LOCK)
    current = study.policy(Config(**lock["policy"]["config"]))
    archived = load(Path("configs/lineage_release.json"))["source_sha256"]
    assert lock["policy"] == {**current, "source": archived}
    assert len(lock["cases"]) == len({e["name"] for e in lock["cases"]}) == 30
    assert len({e["repo"] for e in lock["cases"]}) == 4
    for e in lock["cases"]:
        assert e["name"] not in e["deps"]
        assert e["deps"]
        assert e["repo"] in study.REPOS
        assert e["name"] not in lock["reserve"]


def test_pinned_file_guard(tmp_path):
    data = b"select 1"
    sha = hashlib.sha256(data).hexdigest()
    path = tmp_path / "input.sql"
    checked_write(tmp_path, path, sha, data)
    checked_write(tmp_path, path, sha, data)
    with pytest.raises(ValueError, match="Unsafe"):
        checked_write(tmp_path, tmp_path.parent / "escape.sql", sha, data)
    with pytest.raises(ValueError, match="mismatch"):
        checked_write(tmp_path, path, sha, b"changed")
    path.write_bytes(b"local changes")
    with pytest.raises(ValueError, match="overwrite"):
        checked_write(tmp_path, path, sha, data)


def test_render_public():
    sql, deps = reference_sql(
        """{{ config(materialized='table') }}
    select cast(id as {{ dbt.type_numeric() }}) as amount from {{ ref('orders') }}
    join {{ source('raw','buyers') }} using(id)
    where day = '{{ var("day") }}' {% if is_incremental() %} and a>0 {% endif %}""",
        {"day": "2026-02-04"},
    )
    assert deps == ["buyers", "orders"]
    assert "numeric(28,6)" in sql and "2026-02-04" in sql and "a>0" not in sql


@pytest.mark.parametrize(
    "query",
    [
        "select now()",
        "select * from {{ foo() }}",
        "delete from t",
        "select * from read_csv('test')",
        "select 1; select 2",
    ],
)
def test_disallow_unsupported_sql(query):
    with pytest.raises(ValueError):
        study.render(query + " from {{ ref('upstream') }}", {})


def test_stage_isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(study, "ROOT", tmp_path)
    (tmp_path / "sample").mkdir()
    with duckdb.connect(str(tmp_path / "sample/reference.duckdb")) as c:
        c.execute("create table upstream as select 1 id")
        c.execute("create table secret as select 2 id")
        c.execute("create table answer as select 3 id")
    entry = dict(repo="org/sample", name="answer", deps=["upstream"])
    study.stage(entry, dict(name="answer", description="Aggregate."), {})
    root = tmp_path / "tasks/answer"
    assert not list(root.rglob("*.sql"))
    with duckdb.connect(str(root / "inputs.duckdb")) as c:
        assert c.execute("show tables").fetchall() == [("upstream",)]


@pytest.mark.parametrize(
    "sql,ok",
    [
        ("select 'x' v,1 id from range(2)", True),
        ("select 1 id,'x' v", False),
        ("select 1::bigint id,'x' v from range(2)", False),
        ("select 1 id,'z' v from range(2)", False),
        ("select 1 id,'x' v,0 extra from range(2)", False),
    ],
)
def test_compare_public(tmp_path, sql, ok):
    a, b = tmp_path / "gold.duckdb", tmp_path / "inputs.duckdb"
    with duckdb.connect(str(a)) as c:
        c.execute("create table result as select 1 id,'x' v from range(2)")
    with duckdb.connect(str(b)) as c:
        c.execute("create view result as " + sql)
    assert compare(a, b, "result")["strict"] is ok
    assert not compare(a, None, "result")["strict"]


def test_repair_probe(tmp_path):
    path = tmp_path / "inputs.duckdb"
    with duckdb.connect(str(path)) as c:
        c.execute("create table src as select 1 id")
    columns = [dict(name="id", data_type="INTEGER")]
    sql = "{{ config(materialized='table') }} select id from src"
    assert not preflight(sql, path, columns)
    view = sql.replace("table", "view")
    assert "view" in preflight(view, path, columns)[0]
    assert initial_match(path, view, columns, Counter({(1,): 1}))
    for bad in ["id as bad", "id::double id", "nonexistent"]:
        query = sql.replace("select id", "select " + bad)
        assert preflight(query, path, columns)
        assert not initial_match(path, query, columns, Counter({(1,): 1}))
    with pytest.raises(ValueError):
        preflight("select 1", path, columns)


def test_probe_totals():
    from verify_public import ROOT, verify
    from analytics import tasks

    names = [t[1] for t in tasks()]
    for label, selected in [("views", names), ("faults", names[::3])]:
        report = load(ROOT / (label + ".json"))
        assert verify(label, report, selected)["graded"] == len(selected)
        report["summary"]["strict"] += 1
        with pytest.raises(ValueError, match="summary"):
            verify(label, report, selected)

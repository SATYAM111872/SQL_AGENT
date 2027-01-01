import json
import time
from types import SimpleNamespace

import duckdb
import httpx
import pytest

from sql_engineering_agent import evaluation as ev
from sql_engineering_agent.agent import Trace, load, solve
from sql_engineering_agent.dataset import records
from sql_engineering_agent.execution import Edit, Proposal, classify, dbt, patch, validate_sql
from sql_engineering_agent.provider import Config, Gemini, Ledger, Stop, redact
from sql_engineering_agent.repository import Catalog, connect, inspect_repo, project_root, workspace


@pytest.fixture
def shop(tmp_path):
    src = tmp_path / "test.duckdb"
    with duckdb.connect(str(src)) as c:
        c.execute("create table sales(customer_id int primary key, amount int)")
        c.execute("insert into sales values(1,3)")
    root = tmp_path / "work"
    db = workspace(ev.FIXTURE, root, src)
    return SimpleNamespace(root=root, db=db, src=src, repo=inspect_repo(root))


def test_inspect(shop):
    assert project_root(shop.root.parent) == shop.root
    assert shop.repo["upstream"] == {"orders": ["raw.sales"]}
    assert shop.repo["downstream"]["raw.sales"] == ["orders"]
    assert shop.repo["missing"] == ["totals"]
    assert shop.repo["tests"] and shop.repo["macros"]


def test_catalog(shop):
    cat = Catalog()
    s = cat.load(shop.db, 1)
    assert s["relations"]["main.sales"]["columns"]["customer_id"] == "INTEGER"
    assert s["constraints"] and s["relations"]["main.sales"]["sample"]
    assert cat.load(shop.db, 1) == s and cat.hits == 1
    cat.clear()
    assert not cat.cache
    with connect(shop.db) as c, pytest.raises(duckdb.Error):
        c.execute("drop table sales")


@pytest.mark.parametrize(
    "sql",
    [
        "drop table x",
        "select 1; delete from x",
        "select * from read_csv('file')",
        "{{ run_query('select 1') }}",
        "select * from 'secret.csv'",
        "select {{ config(post_hook='x') }} 1",
        "select * from query('select 1')",
    ],
)
def test_reject(sql):
    with pytest.raises(ValueError):
        validate_sql(sql)


@pytest.mark.parametrize(
    "path",
    [
        "../outside.sql",
        "/models/a.sql",
        "models/../test.sql",
        "profiles.yml",
        r"models\..\eval.sql",
        "models/x.py",
    ],
)
def test_paths(shop, path):
    with pytest.raises(ValueError):
        patch(shop.root, Proposal(plan="x", files=[Edit(path=path, sql="select 1")]), shop.repo)


def test_batch_validation(shop):
    with pytest.raises(ValueError, match="incorrect_ref"):
        patch(
            shop.root,
            Proposal(
                plan="x",
                files=[
                    Edit(path="models/good.sql", sql="select 1"),
                    Edit(path="models/f.sql", sql="select * from {{ ref('no') }}"),
                ],
            ),
            shop.repo,
        )
    assert not (shop.root / "models/good.sql").exists()
    with pytest.raises(ValueError):
        dbt(shop.root, ["run-operation"], [], 2)


@pytest.mark.parametrize(
    "error,kind",
    [
        ("Syntax error", "syntax"),
        ("Ambiguous x", "ambiguous_column"),
        ("column x not found", "missing_column"),
        ("Table t does not exist", "missing_table"),
        ("must appear in group by", "aggregation"),
        ("Compilation Error", "compile"),
        ("timeout", "timeout"),
        ("type mismatch", "type"),
        ("failure in test", "test"),
    ],
)
def test_classify(error, kind):
    assert classify(error) == kind


def test_ledger(tmp_path):
    p = tmp_path / "ledger"
    cfg = Config(daily=2, rpm=1)
    ledger = Ledger(p, cfg)
    idx, _ = ledger.reserve("a", "f", 80)
    with pytest.raises(Stop, match="indeterminate"):
        ledger.reserve("a", "f", 80)
    ledger.finish(idx, "ok", "body", 20, 10)
    assert Ledger(p, cfg).reserve("a", "f", 80) == (None, "body")
    assert ledger.reserve("a", "g", 80)[0] == 0
    assert ledger.usage()["remaining"] == 1
    with pytest.raises(Stop):
        Ledger(p, Config(daily=1)).reserve("b", "g", 80)
    with pytest.raises(Stop):
        Ledger(p, Config(usd=0)).reserve("b", "g", 80)
    with pytest.raises(Stop):
        ledger.reserve("b", "g", 10**8)


def ask(tmp_path, post, retries=0):
    c = Config(retries=retries)
    ledger = Ledger(tmp_path / "requests", c)
    client = Gemini(c, "private", ledger, post=post)
    t = Trace(tmp_path / "events", "r", "i")
    return client.ask("r/i", {}, "generate", Proposal, t, time.monotonic() + 30)


def test_retry(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr(time, "sleep", waits.append)
    replies = iter(
        [
            httpx.Response(429, headers={"Retry-After": "4"}),
            httpx.Response(
                200,
                json={
                    "usageMetadata": {"promptTokenCount": 10, "totalTokenCount": 12},
                    "candidates": [{"content": {"parts": [{"text": "ok"}]}}],
                },
            ),
        ]
    )
    assert ask(tmp_path, lambda *a, **k: next(replies), 1) == "ok"
    assert waits == [4] and Ledger(tmp_path / "requests", Config()).usage()["used"] == 2
    assert "private" not in (tmp_path / "events").read_text()


@pytest.mark.parametrize("code", [403, 429, 503, 0])
def test_errors(tmp_path, code):
    def post(*a, **k):
        if not code:
            raise httpx.TimeoutException("hidden")
        return httpx.Response(code)

    with pytest.raises(Stop):
        ask(tmp_path, post)
    assert Ledger(tmp_path / "requests", Config()).usage()["used"] == 1


def test_redact():
    assert "private" not in redact("Authorization: Bearer private")
    assert "private" not in redact("API_KEY=private")
    assert "AQ." not in redact("AQ." + "a" * 20)


def test_repeated_invalid(shop, tmp_path):
    client = ev.Mock()
    client.ask = lambda *a: "invalid"
    r = solve("r", "test", "x", ev.FIXTURE, shop.src, tmp_path / "trial", "v2", client)
    assert r["reason"] == "repeated_failure" and len(r["history"]) == 2


def test_dbt_repair_isolation_resume(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RUNS", tmp_path)
    run = ev.evaluate(demo=True)
    folder = tmp_path / run / "fixture"
    result = load(folder / "checkpoint.json")
    assert result["errors"] == ["missing_column"]
    assert result["status"] == "passed"
    with connect(folder / "prediction.duckdb") as con:
        assert con.execute("select * from totals order by 1").fetchall() == [(1, 22), (2, 3)]
    with connect(folder / "shop.duckdb") as con:
        assert con.execute("show tables").fetchall() == [("sales",)]
    before = records(folder / "trace.jsonl")
    ev.evaluate(resume=run)
    assert before == records(folder / "trace.jsonl")


def test_compile_repair(shop):
    path = shop.root / "models/totals.sql"
    path.write_text("select * from {{ ref('absent') }}")
    assert dbt(shop.root, ["compile"], ["totals"], 90)[0]["code"]
    path.write_text("select customer_id,amount revenue from {{ ref('orders') }}")
    assert dbt(shop.root, ["build"], ["totals"], 90)[0]["code"] == 0
    assert inspect_repo(shop.root)["upstream"]["totals"] == ["orders"]


def test_adapter(shop, tmp_path):
    suite = tmp_path / "suite"
    (suite / "gold/foo").mkdir(parents=True)
    (suite / "gold/foo/x.duckdb").write_bytes(shop.db.read_bytes())
    (suite / "gold/spider2_eval.jsonl").write_text(
        json.dumps(
            {
                "instance_id": "foo",
                "evaluation": {"func": "duckdb_match", "parameters": {"gold": "x.duckdb"}},
            }
        )
    )
    (suite / "evaluate.py").write_text(
        "import sys,json,pathlib\np=pathlib.Path(sys.argv[2]);r=json.loads((p/'results_metadata.jsonl').read_text());assert (p/r['instance_id']/r['answer_or_path']).exists();print('1.0 1 1')"
    )
    assert ev.score_one(tmp_path, "foo", shop.db, suite) == 1

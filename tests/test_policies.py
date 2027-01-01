"""Additional guardrail, control-flow and failure accounting checks."""

import time
from pathlib import Path

import duckdb
import httpx
import pytest

from sql_engineering_agent import evaluation as ev
from sql_engineering_agent.agent import Trace, load, solve
from sql_engineering_agent.execution import Proposal, dbt, environment, verify
from sql_engineering_agent.provider import Config, Gemini, Ledger, Stop, configuration, delay
from sql_engineering_agent.repository import inside, inspect_repo, workspace


def test_child_environment(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "value")
    monkeypatch.setenv("SQL_AGENT_API_TOKEN", "value")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "value")
    child = environment()
    assert all(
        name not in child for name in ("GEMINI_API_KEY", "SQL_AGENT_API_TOKEN", "AWS_SECRET_ACCESS_KEY")
    )


def test_path_confinement(tmp_path):
    with pytest.raises(ValueError):
        inside(tmp_path, tmp_path.parent / "other.sql")


def test_fixed_and_adaptive_context(tmp_path):
    path = tmp_path / "a.duckdb"
    with duckdb.connect(str(path)) as c:
        c.execute("create table sales(customer_id int, amount int)")
    prompts = []
    client = ev.Mock()

    def fake(*args):
        prompts.append(args[1])
        raise Stop("task_budget")

    client.ask = fake
    for v in ("v0", "v1"):
        state = solve("run", "task", "test", ev.FIXTURE, path, tmp_path / v, v, client)
        assert state["reason"] == "task_budget"
    assert list(prompts[0]["context"]) == ["files"]
    assert "main.sales" in prompts[1]["context"]["relations"]


def test_heuristic_warnings(tmp_path):
    db = tmp_path / "x.duckdb"
    with duckdb.connect(str(db)) as c:
        c.execute("create table totals as select 1 customer_id union all select 1")
    root = tmp_path / "project"
    workspace(ev.FIXTURE, root, db)
    (root / "models/totals.sql").write_text("select 1 customer_id")
    issues = verify(db, root, ["totals"], inspect_repo(root), "Only monthly rolling totals")
    assert any("revenue" in i for i in issues)
    assert any("duplicates" in i for i in issues)
    assert len(issues) == 5


def test_daily_pause_and_retry_after(tmp_path):
    config = Config(daily=0)
    trace = Trace(tmp_path / "trace.jsonl", "r", "t")
    client = Gemini(
        config, "dummy", Ledger(tmp_path / "ledger", config), post=lambda *a, **k: pytest.fail("sent")
    )
    with pytest.raises(Stop, match="daily_budget"):
        client.ask("r/t", {}, "generate", Proposal, trace, time.monotonic() + 10)
    assert delay(httpx.Response(429, headers={"Retry-After": "6"}), 1) == 6


def test_custom_cost_limit(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DAILY_USD_LIMIT", "0.125")
    assert configuration()[0].usd == 0.125
    monkeypatch.setenv("DAILY_USD_LIMIT", "nan")
    with pytest.raises(ValueError):
        configuration()


def test_dbt_subprocess_timeout(tmp_path):
    db = tmp_path / "x.duckdb"
    with duckdb.connect(str(db)):
        pass
    root = tmp_path / "project"
    workspace(ev.FIXTURE, root, db)
    assert dbt(root, ["parse"], [], 0.001)[0]["code"] == 124


def test_frozen_configuration():
    import hashlib

    from sql_engineering_agent.provider import HISTORICAL_SYSTEM as SYSTEM

    frozen = load(Path("configs/frozen.json"))
    assert hashlib.sha256(SYSTEM.encode()).hexdigest() == frozen["system_sha256"]
    assert Config(**frozen["config"]) == Config()


def test_unknown_task_and_invalid_run(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RUNS", tmp_path)
    monkeypatch.setattr(ev, "tasks", lambda: {"demo001": "task"})
    with pytest.raises(ValueError):
        ev.run_path("../outside")
    with pytest.raises(ValueError):
        ev.evaluate(ids=["../outside"])


def test_provider_cached_response(tmp_path):
    calls = []

    def post(*args, **kwargs):
        calls.append(True)
        return httpx.Response(
            200,
            json={
                "usageMetadata": {"promptTokenCount": 10, "totalTokenCount": 16},
                "candidates": [{"content": {"parts": [{"text": "saved"}]}}],
            },
        )

    cfg = Config()
    for _ in range(2):
        client = Gemini(cfg, "dummy", Ledger(tmp_path / "requests", cfg), post=post)
        resp = client.ask(
            "r/t",
            {},
            "generate",
            Proposal,
            Trace(tmp_path / "trace.jsonl", "r", "t"),
            time.monotonic() + 30,
        )
        assert resp == "saved"
    assert len(calls) == 1
    assert "cache_hit" in (tmp_path / "trace.jsonl").read_text()

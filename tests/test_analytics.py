import sys
from collections import Counter
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path("scripts").resolve()))
import analytics
import analytics_faults
import score_analytics as score
import reproduce_analytics as replica
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.provider import Config

COLUMNS = [dict(name="k", data_type="BIGINT"), dict(name="v", data_type="VARCHAR")]


def test_release_and_task_inventory():
    entries = list(analytics.tasks())
    assert len(entries) == 30
    assert Counter(x[0] for x in entries) == {"music": 15, "store": 15}
    assert len({x[1] for x in entries}) == len(entries)
    assert {x[1] for x in entries} == set(score.queries())
    frozen = load(analytics.LOCK)
    # This study was published at 014a935. Its source is pinned independently
    # from the active release, while the runner, tasks and config remain unchanged.
    current = analytics.freeze(Config(**frozen["config"]))
    assert frozen["source"] == load(Path("configs/lineage_release.json"))["source_sha256"]
    assert {**current, "source": frozen["source"]} == frozen


@pytest.mark.parametrize(
    "sql,coverage,strict",
    [
        ("select 1::bigint k, 'a' v from range(2)", 2, True),
        ("select 1::bigint k, 'a' v", 2, False),
        ("select 1::bigint k, 'b' v from range(2)", 2, False),
        ("select 'a' v, 1::bigint k from range(2)", 2, False),
        ("select 1::bigint k, 'a' v, 0 extra from range(2)", 2, False),
        ("select 1 k, 'a' v from range(2)", 1, False),
        ("select 1::bigint k from range(2)", 1, False),
    ],
)
def test_strict(tmp_path, sql, coverage, strict):
    db = tmp_path / "prediction.duckdb"
    with duckdb.connect(str(db)) as con:
        con.execute("create table actual as " + sql)
    result = score.compare(db, "actual", COLUMNS, Counter({(1, "a"): 2}))
    assert result["strict"] is strict
    assert result["covered"] == coverage


def test_missing_is_not_credit(tmp_path):
    assert not score.compare(None, "actual", COLUMNS, Counter())["strict"]
    save(
        tmp_path / "checkpoint.json",
        {
            "history": [{"steps": [], "changed_files": []}],
            "best": 0,
            "duration": 1,
            "status": "passed",
            "reason": "checks_passed",
        },
    )
    (tmp_path / "trace.jsonl").touch()
    case = score.measure(tmp_path, "p", "actual", COLUMNS, Counter({(1, "a"): 2}))
    assert not case["strict"]
    assert score.summary([case])["regression"] is None
    passing = dict(case, first_strict=True, strict=True)
    assert score.summary([passing])["recovery"] is None
    stats = score.summary([passing, dict(case, strict=True), dict(passing, strict=False)])
    assert stats["recovery"] == 1 and stats["regression"] == 0.5


@pytest.mark.parametrize("mode", range(4))
def test_injected_fault(mode):
    sql = analytics_faults.damage(
        "{{ config(materialized='table') }} select 1 as k, 2::bigint as v;", "v", mode
    )
    assert sql.startswith("{{ config(")
    with duckdb.connect() as db:
        query = sql.split("}}")[1]
        if mode == 3:
            with pytest.raises(duckdb.BinderException):
                db.execute(query)
        else:
            actual = [(c[0], str(c[1])) for c in db.execute(query).description]
            assert actual != [("k", "INTEGER"), ("v", "BIGINT")]


def test_reject_incomplete(tmp_path):
    (tmp_path / "sample").mkdir()
    save(tmp_path / "sample/checkpoint.json", dict(status="paused", history=[{}]))
    with pytest.raises(ValueError, match="Incomplete"):
        score.ensure_closed(tmp_path, [("music", "sample", [], "")])


def test_replica_validates_lock(tmp_path, monkeypatch):
    original = analytics.LOCK
    cfg = Config(**load(original)["config"])
    monkeypatch.setattr(replica, "configuration", lambda: (cfg, ""))
    # Reproduce the source identity of the archived checkout for this unit test.
    monkeypatch.setattr(analytics, "fingerprint", lambda: load(original)["source"])
    monkeypatch.setattr(analytics, "ROOT", tmp_path)
    monkeypatch.setattr(analytics, "prepare", lambda cfg: save(analytics.LOCK, analytics.freeze(cfg)))
    replica.prepare_inputs()
    assert analytics.LOCK == original
    assert load(tmp_path / "replica_lock.json") == load(original)
    monkeypatch.setattr(analytics, "freeze", lambda cfg: {})
    with pytest.raises(ValueError, match="published source"):
        replica.prepare_inputs()


def test_fault_replay_only_requests_repairs():
    class Client:
        cfg = Config()

        def ask(self, task, prompt, kind, schema, trace, deadline):
            assert kind == "repair"
            return "fixed"

    proposal = analytics_faults.Proposal(plan="build", files=[dict(path="models/a.sql", sql="select 1")])
    client = analytics_faults.Replay(Client(), proposal)
    events = []
    assert client.ask("a", {}, "generate", None, events.append, 0) == proposal.model_dump_json()
    assert events == ["replayed_fault"]
    assert client.ask("a", {}, "repair", None, events.append, 0) == "fixed"
    with pytest.raises(ValueError, match="Unexpected"):
        client.ask("a", {}, "plan", None, events.append, 0)

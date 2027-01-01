import sys
from pathlib import Path

import pytest

from sql_engineering_agent.semantics.policy import passthrough, propose, peer_types
from sql_engineering_agent.agent import load
from sql_engineering_agent.provider import Config

sys.path.insert(0, str(Path("scripts").resolve()))
import replication
from score_width import run


@pytest.mark.parametrize(
    "sql,expected",
    [
        ("select id, amount as total, cast(k as int) as k from main.a", {"id"}),
        ("with x as (select count(*) as n from main.a) select n from x", set()),
        ("with x as (select id from main.a) select x.id, b.n from x join main.b b using(id)", {"n"}),
        ("select * from main.a", set()),
        ("select x.id as id from main.a x", {"id"}),
        ("select count(*) as n from main.a", set()),
        ("select 1 union all select 2", set()),
        ("select (", set()),
    ],
)
def test_direct_projections(sql, expected):
    assert passthrough(sql) == expected


def test_peer_declarations_disagree(tmp_path):
    (tmp_path / "models").mkdir()
    (tmp_path / "models/a.yml").write_text("""models:
- name: a
  columns:
  - {name: event_day, data_type: date}
  - {name: flag, data_type: boolean}
- name: b
  columns:
  - {name: event_day, data_type: timestamp}
- name: target
  columns:
  - {name: flag, data_type: varchar}
""")
    assert peer_types(tmp_path, "target") == {"event_day": None, "flag": "BOOLEAN"}


def test_hold_direct_narrowing_but_allow_derived_measure():
    audit = propose(
        "fact", {"id": "BIGINT", "n": "HUGEINT"}, {"id": "INTEGER", "n": "INTEGER"}, {}, {"id"}
    )
    assert set(audit["conflicts"]) == {"id"}
    assert audit["wanted"] == {"n": "INTEGER"}


def test_duration_consensus_and_identifier_protection():
    fields = {"user_id": "BIGINT", "work_seconds": "BIGINT", "other": "VARCHAR"}
    peers = {f"part{i}_seconds": "INTEGER" for i in range(4)}
    peers.update(user_id="INTEGER", mean_seconds="DOUBLE", other="BOOLEAN")
    result = propose("stg_records", fields, {}, peers, set(fields))
    assert result["wanted"] == {"work_seconds": "INTEGER", "other": "BOOLEAN"}
    peers["extra_seconds"] = "DOUBLE"
    assert "work_seconds" not in propose("stg_records", fields, {}, peers, set(fields))["wanted"]
    assert not propose("fct_records", fields, {}, peers, set(fields))["wanted"]


def test_replay_and_replication_policy():
    run(True)
    replication.verify(Config(**load(replication.trial.prior.generation.LOCK)["config"]))
    pairs = replication.schedule()
    assert len(pairs) == 8
    assert all(len({e["repo"] for e, _, _ in group}) == 2 for group in pairs)
    assert not set(load(replication.POOL)) & set(load(replication.tasks.POOL))

import json
import sys
from pathlib import Path

import duckdb
import pytest

from sql_engineering_agent.agent import load
from sql_engineering_agent.interface import evidence, preflight, runner
from sql_engineering_agent.planning import __main__ as cli
from sql_engineering_agent.provider import Config

sys.path.insert(0, str(Path("scripts").resolve()))
import interface_trial as trial


@pytest.fixture
def fixture(tmp_path):
    db = tmp_path / "task/inputs.duckdb"
    db.parent.mkdir()
    with duckdb.connect(str(db)) as con:
        con.execute("create table events as select * from (values (1,'01'),(2,'23')) t(id,code)")
    contract = dict(
        model="orders",
        published={
            "ID": dict(type="BIGINT", tests=dict(unique=True, not_null=True)),
            "code": dict(tests=dict(accepted_values=["01", "23"])),
        },
        keys=[dict(unique_together=["ID", "code"])],
        interface=dict(fields=["ID", "code"], projection="exact"),
    )
    return db, contract


def test_lossless_rewrite_and_null_preservation(fixture):
    db, c = fixture
    sql, report = preflight.check(db, "select id,code from main.events;", c)
    assert report == dict(ok=True, issues=[], casts=["ID"], aliases=["ID"])
    with duckdb.connect(str(db)) as con:
        assert con.execute(sql).fetchall() == [(1, "01"), (2, "23")]
    _, again = preflight.check(db, sql, c)
    assert again == dict(ok=True, issues=[], casts=[], aliases=[])
    _, result = preflight.check(db, "select nullif(id,1) as ID, code from events", c)
    assert result["casts"] == ["ID"] and result["issues"] == ["null ID"]


@pytest.mark.parametrize("expr", ["'01'", "1.1", "null", "'no'", "10000000000000000000000"])
def test_never_coerce_lossy_or_unobserved_values(expr, fixture):
    db, c = fixture
    _, report = preflight.check(db, f"select {expr} as ID, code from events", c)
    assert report["ok"] and not report["casts"]
    assert any(e.startswith("type ID") for e in report["issues"])


def test_domain_and_uniqueness(fixture):
    db, c = fixture
    _, r = preflight.check(db, "select 1 as ID, 'xx' as code, id as helper from events", c)
    assert set(r["issues"]) == {
        "duplicate ID",
        "duplicate combination ID,code",
        "domain code",
        "extra helper",
    }
    c["interface"]["projection"] = "partial"
    c["roles"] = {"src_id": dict(alias_prefix="src", dimension="cities")}
    _, r = preflight.check(db, "select id, code, id as src_id from events", c)
    assert r["issues"] == ["no descriptive fields from cities for role src_id"]


@pytest.mark.parametrize(
    "sql",
    [
        "drop table events",
        "select id from events; delete from events",
        "select * from read_csv_auto('never.csv')",
        "select * from {{ ref('model') }}",
        "select cast('private_value' as int) as ID",
        "select unavailable from events",
    ],
)
def test_no_external_or_unfiltered_error_feedback(fixture, sql):
    db, c = fixture
    before = db.read_bytes()
    _, r = preflight.check(db, sql, c)
    assert not r["ok"] and r["issues"] and "private_value" not in str(r)
    assert before == db.read_bytes()


@pytest.mark.parametrize(
    "ok,issues,accepted",
    [
        (True, [], True),
        (True, ["a"], True),
        (False, [], False),
        (True, ["z"], False),
        (True, ["b", "a"], False),
    ],
)
def test_monotone_repair(ok, issues, accepted):
    assert preflight.better(dict(ok=True, issues=["a", "b"]), dict(ok=ok, issues=issues)) is accepted


def test_only_revise_if_authorized_and_needed(tmp_path, fixture):
    _, c = fixture
    assert runner.choose(None, tmp_path, c, "select id from events", "offline", False)
    assert runner.choose(None, tmp_path, c, "select id,code from events", "offline")

    class Client:
        cfg = Config()

        def ask(self, task, prompt, kind, *rest):
            assert kind == "repair"
            assert prompt["tasks"][0]["problem"] == ["missing code"]
            return json.dumps(
                dict(answers=[dict(model="orders", plan="bad", sql="select code from events")])
            )

    chosen = runner.choose(Client(), tmp_path, c, "select id from events", "offline")
    assert "code" not in chosen
    assert not load(tmp_path / "selection.json")["accepted"]


def test_partial_fact_requires_event_grain_and_all_roles(tmp_path):
    (tmp_path / "models").mkdir()
    meta = dict(
        rows=2,
        columns=dict(event_id="INTEGER", origin_id="INTEGER", dest_id="INTEGER", amount="DOUBLE"),
        counts={"event_id": dict(distinct=2, nulls=0)},
    )
    c = dict(
        model="fct_events",
        published={"event_id": dict(tests={"unique": True})},
        required_by_consumers=[],
        roles={key: dict(dimension="dim_place") for key in ("origin_id", "dest_id")},
        inputs=dict(events=meta, dim_place=dict(rows=3, columns=dict(origin_id="INTEGER"), counts={})),
        projection="partial",
    )
    contract = evidence.build(tmp_path, c)["interface"]
    assert contract["fields"] == list(meta["columns"])
    assert contract["join_candidates"][0][0][1] == "origin_id"
    assert contract["observed_unique"] == dict(events=["event_id"])
    c["published"]["event_id"]["tests"].clear()
    assert evidence.build(tmp_path, c)["interface"]["fields"] == ["event_id"]


def test_cli_contract_preview_and_dbt(fixture, tmp_path, monkeypatch, capsys):
    db, _ = fixture
    project = tmp_path / "project"
    models = project / "models"
    models.mkdir(parents=True)
    (project / "dbt_project.yml").write_text("name: test_project")
    (models / "orders.sql").write_text("select 'private_target'")
    (models / "consumer.sql").write_text("select code from {{ ref('orders') }}")
    (models / "models.yml").write_text("""version: 2
models:
  - name: orders
    columns:
      - name: ID
        data_type: bigint
        tests: [unique]
  - name: events
    columns:
      - name: code
        description: Purchase category
""")
    args = [
        "--interface",
        "--project",
        str(project),
        "--database",
        str(db),
        "--model",
        "orders",
        "--input",
        "events",
        "--objective",
        "One record per order",
    ]
    monkeypatch.setattr(cli, "configuration", lambda: pytest.fail("No hosted call"))
    cli.main(args)
    contract = json.loads(capsys.readouterr().out)
    assert "private_target" not in str(contract)
    assert contract["interface"]["fields"] == ["ID", "code"]
    assert contract["interface"]["unambiguous_names"]["ID"] == ["events", "id", "INTEGER"]
    assert contract["interface"]["upstream"]["events"]["fields"]["code"] == "Purchase category"
    with pytest.raises(SystemExit):
        cli.main(args + ["--review-types"])

    class Client:
        cfg = Config()

        def ask(self, task, prompt, kind, *rest):
            assert "interface.fields" in prompt["instructions"]
            sql = "select id from events" if kind == "generate" else "select id,code from events"
            return json.dumps(dict(answers=[dict(model="orders", plan="pass through", sql=sql)]))

    monkeypatch.setattr(cli, "configuration", lambda: (Config(), "offline"))
    monkeypatch.setattr(cli, "Ledger", lambda *args: None)
    monkeypatch.setattr(cli, "Gemini", lambda *args: Client())
    out = tmp_path / "out"
    cli.main(args + ["--generate", "--revise", "--output", str(out)])
    checks = load(out / "checks.json")
    assert checks["accepted"] and checks["status"] == "checks_passed"
    assert "code" in load(out / "selected.json")["models/orders.sql"]
    assert (models / "orders.sql").read_text() == "select 'private_target'"


def test_study_disjoint_and_paired():
    trial.verify(Config(**load(trial.previous.prior.generation.LOCK)["config"]))
    pairs = trial.schedule()
    assert len(pairs) == 20
    seen = set()
    for pair in pairs:
        assert len({e["repo"] for e, _, _ in pair}) == 2
        seen.update((e["repo"], e["name"]) for e, _, _ in pair)
    assert len(seen) == 40
    for manifest in [trial.tasks.loader.LOCK, Path("configs/replication_tasks.json")]:
        assert not {r for r, n in seen}.intersection(load(manifest)["inputs"])


@pytest.mark.parametrize("timing,repairs,revised", [(2, 2, 1), (2, 0, 1), (5, 1, 1)])
def test_reject_inconsistent_cost_or_repair_totals(timing, repairs, revised):
    from score_interface import usage

    with pytest.raises(ValueError, match="Batch accounting"):
        usage(
            [dict(batch=0, revised=revised)],
            [
                dict(
                    seconds=3,
                    generation_seconds=timing,
                    repairs=repairs,
                    requests=3,
                    tokens=10,
                    usd=0.001,
                )
            ],
            "interface",
        )


def test_two_jobs_share_one_charge_but_both_wait():
    from score_interface import usage

    result = usage(
        [dict(batch=0, revised=0)] * 2,
        [dict(seconds=12, generation_seconds=8, repairs=0, requests=1, tokens=20, usd=0.002)],
        "baseline",
    )
    assert result["mean_usd"] == 0.001 and result["tokens"] == 20
    assert result["mean_seconds"] == 12 and result["throughput_seconds"] == 6


def test_grader_rejects_skipped_cases():
    from score_interface import report

    with pytest.raises(ValueError, match="Cohort mismatch"):
        report([], {})

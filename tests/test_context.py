import json
import sys
from pathlib import Path

import duckdb
import pytest

from sql_engineering_agent.agent import load
from sql_engineering_agent.contextual import evidence, runner
from sql_engineering_agent.planning import __main__ as cli
from sql_engineering_agent.provider import Config

sys.path.insert(0, str(Path("scripts").resolve()))
import context_trial as trial
from score_context import validate_case


@pytest.fixture
def example(tmp_path):
    root = tmp_path / "project"
    models = root / "models"
    models.mkdir(parents=True)
    (root / "dbt_project.yml").write_text("name: local")
    (models / "orders.sql").write_text("select 'never_open_this' as id")
    (models / "report.sql").write_text("select order_id, category from {{ ref('orders') }}")
    (root / "README.md").write_text(
        "orders is a model of purchases\\n```sql\\norders secret query\\n```\\n"
        "select field from orders\\norders secret_key\\norders | arbitrary\\norders_v2 test".replace(
            "\\n", "\n"
        )
    )
    (models / "schema.yml").write_text("""version: 2
models:
  - name: orders
    description: "{{ doc('transactions') }}"
    data_tests:
      - dbt_utils.unique_combination_of_columns:
          arguments:
            combination_of_columns: [order_id, category]
    columns:
      - name: order_id
        data_type: bigint
        tests: [unique, not_null]
""")
    path = tmp_path / "upstream.duckdb"
    with duckdb.connect(str(path)) as con:
        con.execute("""create table incoming as select * from
           (values (1::bigint,'OPEN ','2024-12-31','{"city":"Lima","secret_key":1}'),
                   (2::bigint,'open','bad','{"city":"Quito","secret_key":2}'),
                   (3::bigint,null,null,'invalid'))
           t(order_id,category,event_date,payload)""")
        con.execute("create table blocked as select 42 hidden")
    args = [
        "--project",
        str(root),
        "--model",
        "orders",
        "--database",
        str(path),
        "--input",
        "incoming",
        "--profile",
        "--objective",
        "Return the required attributes",
    ]
    return args, tmp_path / "output"


def test_preview_local_only(example, monkeypatch, capsys):
    args, out = example
    monkeypatch.setattr(cli, "configuration", lambda: pytest.fail("Provider should not be accessed"))
    cli.main(args)
    result = json.loads(capsys.readouterr().out)
    assert result["required_by_consumers"] == ["category"]
    assert result["keys"] == [{"unique_together": ["order_id", "category"]}]
    assert result["description"] == "transactions"
    assert result["project_notes"] == ["orders is a model of purchases"]
    assert set(result["inputs"]) == {"incoming"}
    facts = result["inputs"]["incoming"]["counts"]
    assert facts["category"] == dict(nulls=1, distinct=2, distinct_after_lower_trim=1, untrimmed=1)
    assert facts["payload"]["object_fields"] == ["city"]
    assert facts["event_date"]["invalid_time"] == 1
    assert facts["event_date"]["%Y-%m-%d"] == 1
    for token in ("never_open_this", "Lima", "Quito", "secret_key", "OPEN", "2024-12-31"):
        assert token not in json.dumps(result)
    assert not out.exists()
    with pytest.raises(SystemExit):
        cli.main(args + ["--revise"])


def test_profiled_cli_real_dbt_revision(example, monkeypatch):
    args, out = example
    calls = []

    class Client:
        cfg = Config()

        def ask(self, task, prompt, kind, *rest):
            calls.append(kind)
            fields = "order_id"
            if kind == "repair":
                assert prompt["tasks"][0]["problem"]["missing"] == ["category"]
                fields += ",category"
            return json.dumps(
                dict(
                    answers=[
                        dict(model="orders", plan="project", sql=f"select {fields} from main.incoming")
                    ]
                )
            )

    monkeypatch.setattr(cli, "configuration", lambda: (Config(), "offline"))
    monkeypatch.setattr(cli, "Gemini", lambda *args: Client())
    monkeypatch.setattr(cli, "Ledger", lambda *args: None)
    cli.main(args + ["--generate", "--revise", "--output", str(out)])
    checks = load(out / "checks.json")
    assert checks["accepted"] and checks["status"] == "checks_passed"
    assert "category" in load(out / "selected.json")["models/orders.sql"]
    assert calls == ["generate", "repair"]


@pytest.mark.parametrize(
    "ran,missing,extra,accepted",
    [
        (False, [], [], False),
        (True, ["a"], [], False),
        (True, [], ["b"], False),
        (True, ["b"], [], False),
        (True, [], [], True),
    ],
)
def test_require_strictly_fewer_violations(ran, missing, extra, accepted):
    assert (
        runner.improve(
            dict(ran=True, missing=["a"], extra=[]), dict(ran=ran, missing=missing, extra=extra)
        )
        == accepted
    )
    assert runner.improve({"ran": False}, {"ran": ran}) == ran


def test_batch_binds_answers_by_name_and_rejects_duplicates(tmp_path):
    items = [dict(model="x"), dict(model="y")]

    class Client:
        cfg = Config()

        def ask(self, *args):
            return json.dumps(
                dict(answers=[dict(model=m, sql=f"select 1 as {m}", plan="project") for m in ("y", "x")])
            )

    assert runner.request(Client(), items, tmp_path, "demo") == ["select 1 as x", "select 1 as y"]
    with pytest.raises(ValueError, match="Ambiguous"):
        runner.request(Client(), items[:1] * 2, tmp_path, "demo")
    with pytest.raises(ValueError, match="Wrong cached"):
        runner.request(Client(), [dict(model="z")], tmp_path, "demo")
    with pytest.raises(ValueError, match="Missing or duplicate"):
        runner.request(Client(), [dict(model="z")], tmp_path / "other", "demo")
    with pytest.raises(ValueError, match="too large"):
        runner.request(Client(), [dict(model="z", objective="a" * 40000)], tmp_path, "demo")


def test_frozen_schedule_and_isolation():
    trial.verify(Config(**load(trial.prior.generation.LOCK)["config"]))
    schedules = list(trial.schedule(trial.cohort.cases()))
    assert len(schedules) == 24 and sum(len(x) for x in schedules) == 47
    seen = {e["repo"] for group in ("dev", "holdout") for _, e, _, _ in trial.prior.cases(group)}
    for batch in schedules:
        assert len({e["repo"] for e, _, _ in batch}) == len(batch)
        assert len({e["name"] for e, _, _ in batch}) == len(batch)
        assert not seen.intersection(e["repo"] for e, _, _ in batch)


def test_reject_false_cast_credit():
    c = load(Path("reports/planning/dev.json"))["cases"][0]
    record = dict(
        initial=c["A"],
        selected=c["A"],
        final=dict(c["A"], seconds=10),
        casts=0,
        accepted=False,
        task=c["task"],
        revised=None,
    )
    with pytest.raises(ValueError, match="Unexpected"):
        validate_case(record)


def test_invalid_date_is_not_accepted_as_clean(example):
    args, _ = example
    profiles, _ = evidence.profile(Path(args[args.index("--database") + 1]))
    assert profiles["incoming"]["counts"]["event_date"]["invalid_time"] == 1

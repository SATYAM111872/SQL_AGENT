import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sql_engineering_agent import api
from sql_engineering_agent import evaluation as ev
from sql_engineering_agent.agent import Trace, load, save
from sql_engineering_agent.dataset import splits
from sql_engineering_agent.metrics import paired, percentile, report, rows, summary, wilson
from sql_engineering_agent.provider import Config, configuration
from sql_engineering_agent.repository import check_content


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RUNS", tmp_path)
    monkeypatch.setattr(api, "RUNS", tmp_path)
    monkeypatch.setattr(api, "configuration", lambda: (Config(), ""))
    name = "0123456789ab"
    root = tmp_path / name
    (root / "t001").mkdir(parents=True)
    save(
        root / "run.json",
        dict(
            run_id=name,
            variant="v0",
            ids=["t001", "t002"],
            split="dev",
            demo=False,
            assets=None,
            model="mock",
            config={},
            revision="test",
        ),
    )
    save(root / "t001/checkpoint.json", dict(status="failed", reason="test", history=[], duration=12))
    save(root / "t001/score.json", dict(score=1))
    tr = Trace(root / "t001/trace.jsonl", name, "t001")
    tr("model_requested")
    tr("model_completed", attempt=0, input=3, output=5, cost=0.5)
    return name


def test_dashboard(run, monkeypatch):
    monkeypatch.delenv("SQL_AGENT_API_TOKEN", raising=False)
    c = TestClient(api.app)
    assert c.get("/health").json()["status"] == "ok"
    assert "Evaluation runs" in c.get("/").text
    assert c.get("/runs").json()["runs"][0]["metrics"]["tokens"] == 8
    assert c.get(f"/runs/{run}/metrics").json()["accuracy"] == 1
    assert len(c.get(f"/runs/{run}/trace").json()) == 2
    assert c.get(f"/runs/{run}/trace?task=../secret").status_code == 404
    assert c.get("/runs/not-a-run").status_code == 404
    assert c.post("/tasks/run", json=dict(task="t001")).status_code == 403
    assert c.post("/tasks/run", json=dict(task="../other")).status_code == 422
    monkeypatch.setenv("SQL_AGENT_API_TOKEN", "local")
    monkeypatch.setattr(api, "tasks", lambda: {"t001": "demo"})
    monkeypatch.setattr(api, "evaluate", lambda *a, **kw: run)
    assert c.post(
        "/tasks/run", json=dict(task="t001"), headers={"Authorization": "Bearer local"}
    ).json() == {"run_id": run}


def test_metrics_report(run, tmp_path):
    r = rows(run)
    m = summary(r)
    assert (m["attempted"], m["scheduled"], m["accuracy"], m["check_pass"]) == (1, 2, 1, 0)
    assert m["tokens"] == 8 and m["usd_per_correct"] == 0.5
    assert m["tests"] is None
    assert "100.00" in report([run], tmp_path / "out")
    assert (tmp_path / "out/baseline_results.csv").is_file()
    assert len((tmp_path / "out/task_results.jsonl").read_text().splitlines()) == 2
    assert percentile([1, 2, 3], 95) == pytest.approx(2.9)
    assert wilson(1, 3)[0] == pytest.approx(0.06149, abs=0.0001)
    assert summary([])["accuracy"] is None


def test_paired(run):
    a = rows(run)
    b = [dict(a[0], score=0)]
    assert paired(a, b)["broken"] == ["t001"]
    assert paired(b, a)["fixed"] == ["t001"]
    assert paired(b, a)["exact_p"] == 1


def test_splits():
    ids = json.loads(Path("configs/splits.json").read_text())
    assert splits(ids["all"]) == ids
    assert len(set(ids["all"])) == 68
    assert not {i[:-3] for i in ids["dev"]} & {i[:-3] for i in ids["test"]}


@pytest.mark.parametrize(
    "text", ["{{ env_var('SECRET') }}", "post-hook: something", "select read_blob('x')"]
)
def test_content(text):
    with pytest.raises(ValueError):
        check_content(text)


def test_configuration(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for name in ["GEMINI_API_KEY", "LLM_API_KEY_1", "LLM_API_KEY_2", "KEY_INDEX", "QUOTA_PROJECT"]:
        monkeypatch.delenv(name, raising=False)
    (tmp_path / ".env").write_text("GEMINI_API_KEY=a,b,c\n")
    assert configuration()[1] == "a"
    monkeypatch.setenv("KEY_INDEX", "2")
    assert configuration()[1] == "b" and configuration()[0].project == "shared"


def test_resume_after_interruption(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RUNS", tmp_path)

    def interrupt(*args):
        raise KeyboardInterrupt()

    original = ev.solve
    monkeypatch.setattr(ev, "solve", interrupt)
    with pytest.raises(KeyboardInterrupt):
        ev.evaluate(demo=True, run_id="abcdef123456")
    assert load(tmp_path / "abcdef123456/run.json")["ended"] is None
    monkeypatch.setattr(ev, "solve", original)
    run = ev.evaluate(resume="abcdef123456", demo=True)
    assert rows(run)[0]["checks"]

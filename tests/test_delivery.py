import zipfile

import pytest

from sql_engineering_agent import dataset as ds
from sql_engineering_agent import evaluation as ev
from sql_engineering_agent import metrics
from sql_engineering_agent.agent import load, save


def test_attribution(tmp_path, monkeypatch):
    monkeypatch.setattr(metrics, "EXAMPLES", tmp_path)
    d = tmp_path / "shop001"
    d.mkdir()
    assert metrics.unchanged("shop001", d) is None
    (d / "shop.duckdb").write_bytes(b"first")
    (d / "prediction.duckdb").write_bytes(b"first")
    assert metrics.unchanged("shop001", d)
    (d / "prediction.duckdb").write_bytes(b"second")
    assert not metrics.unchanged("shop001", d)


def test_grader_tamper_detection(tmp_path):
    script = tmp_path / "evaluate.py"
    script.write_text("print('unexpected')")
    with pytest.raises(RuntimeError):
        ds.verify_script(script)


def test_setup_rejects_traversal(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ds, "checkout", lambda: None)
    monkeypatch.setattr(ds, "tasks", lambda: {"shop001": "total"})
    ds.DBT.mkdir(parents=True)
    for archive in ["DBT_start_db.zip", "dbt_gold.zip"]:
        with zipfile.ZipFile(ds.DBT / archive, "w") as z:
            z.writestr("../escape", "invalid")
    with pytest.raises(ValueError, match="Invalid archive"):
        ds.setup("drive", "all")
    assert not (ds.DBT.parent / "escape").exists()


def test_mirror_missing_file_preserves_coverage(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(ds, "checkout", lambda: None)
    monkeypatch.setattr(ds, "tasks", lambda: {"shop001": "total"})
    monkeypatch.setattr(ds, "gold_paths", lambda: {"shop001": tmp_path / "grader"})
    monkeypatch.setattr(ds, "fetch", lambda src, dest: None)
    ds.DBT.mkdir(parents=True)
    with pytest.raises(RuntimeError, match="shop001"):
        ds.setup("mirror", "all")
    with pytest.raises(ValueError):
        ds.setup("mirror", "all", task="../outside")


def test_failed_retry_is_independent(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "RUNS", tmp_path)
    run = "abcdef123456"
    root = tmp_path / run
    (root / "shop001").mkdir(parents=True)
    save(root / "run.json", dict(ids=["shop001"], split="dev", variant="v1", demo=False))
    save(root / "shop001/checkpoint.json", dict(status="failed"))
    monkeypatch.setattr(ev, "tasks", lambda: {"shop001": "test"})
    monkeypatch.setattr(ev, "configuration", lambda: (ev.Config(), ""))
    monkeypatch.setattr(ev, "EXAMPLES", tmp_path / "empty")
    new = ev.evaluate(resume=run, failed=True)
    assert new != run
    assert load(tmp_path / new / "run.json")["split"] == "rerun-" + run
    assert load(root / "shop001/checkpoint.json")["status"] == "failed"

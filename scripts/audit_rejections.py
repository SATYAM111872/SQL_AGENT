"""Replay historical rejected proposals offline in disposable projects, never score them."""

import argparse
import sqlite3
import tempfile
from pathlib import Path

from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import EXAMPLES
from sql_engineering_agent.evaluation import RUNS, run_path
from sql_engineering_agent.execution import Proposal, classify, dbt, patch
from sql_engineering_agent.repository import inspect_repo, workspace


def audit(refresh=None):
    run = "0aedbbe2b4cd"
    ledger = sqlite3.connect("file:runs/budget.sqlite?mode=ro", uri=True)
    path = Path("reports/replay_v3.json")
    previous = {r["task"]: r for r in load(path)} if refresh and path.exists() else {}
    out = []
    for folder in sorted(run_path(run).iterdir()):
        if not (folder / "checkpoint.json").is_file():
            continue
        task = folder.name
        state = load(folder / "checkpoint.json")
        if state["reason"] not in ("unsafe", "incorrect_ref", "compile"):
            continue
        if task in previous and task not in refresh:
            out.append(previous[task])
            continue
        raw = ledger.execute(
            "select body from requests where task=? and status='ok' order by id limit 1",
            (run + "/" + task,),
        ).fetchone()[0]
        proposal = Proposal.model_validate_json(raw)
        record = dict(
            task=task,
            original=state["reason"],
            original_stage=state["history"][0]["stage"],
            static_pass=False,
            compile=None,
        )
        with tempfile.TemporaryDirectory(dir=RUNS) as tmp:
            root = Path(tmp) / "work"
            source = EXAMPLES / task
            try:
                workspace(source, root, source / (task[:-3] + ".duckdb"))
                repo = inspect_repo(root)
                patch(root, proposal, repo)
                record["static_pass"] = True
                step = dbt(root, ["compile"], [Path(e.path).stem for e in proposal.files], 120)[0]
                record["compile"] = step["code"] == 0
                if step["code"]:
                    print(task, step["stdout"][:420], flush=True)
                    record["category"] = classify(step["stdout"] + step["stderr"])
            except ValueError as exc:
                print(task, str(exc)[:120], flush=True)
                record["category"] = classify(str(exc))
        out.append(record)
        print(record, flush=True)
    save(path, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh", nargs="+")
    audit(parser.parse_args().refresh)

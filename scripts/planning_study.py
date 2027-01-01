"""Generation only. Baseline cases supplied by the frozen two development cohorts."""

import sys
from dataclasses import asdict
from pathlib import Path

from check_freeze import digest
from grounded_study import release, FREEZE, verify_task
from review_study import tasks, manifest, LOCK as REVIEW
from sql_engineering_agent.agent import save, load
from sql_engineering_agent.provider import configuration, Gemini, Ledger
from sql_engineering_agent.planning.generate import generate

LOCK = Path("configs/planning_generation.json")


def identity(cfg):
    files = [FREEZE, REVIEW, Path(__file__), Path("src/sql_engineering_agent/planning/generate.py")]
    return dict(config=asdict(cfg), files={p.name: digest(p) for p in files})


def check(cfg):
    if identity(cfg) != load(LOCK) or release(cfg) != load(FREEZE) or manifest(cfg) != load(REVIEW):
        raise ValueError("Policy changed")


def infer():
    cfg, key = configuration()
    check(cfg)
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for _, e, root, project in tasks():
        name = e["name"]
        task = root / "tasks" / name
        dest = root / "planned" / name
        if (dest / "checkpoint.json").exists() and load(dest / "checkpoint.json")["status"] in (
            "passed",
            "failed",
        ):
            continue
        verify_task(e, task)
        state = generate(project, task, name, dest, client, "planned-" + project.name)
        print(project.name, name, state["status"], round(state["duration"], 2), flush=True)
        if state["status"] == "paused":
            break


if __name__ == "__main__":
    if sys.argv[1:] == ["freeze"] and not LOCK.exists():
        save(LOCK, identity(configuration()[0]))
    elif sys.argv[1:] == ["infer"]:
        infer()
    else:
        raise SystemExit("Expected freeze or infer")

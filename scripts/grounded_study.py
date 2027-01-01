"""Paired development inference. Never import scorers or open target SQL."""

import sys
from pathlib import Path
from dataclasses import asdict

from check_freeze import fingerprint, digest
from public_models import LOCK, ROOT
from sql_engineering_agent.agent import solve, load, save
from sql_engineering_agent.provider import configuration, Gemini, Ledger
from sql_engineering_agent.repository import connect

FREEZE = Path("configs/grounded_release.json")
TRACK = "grounded"


def release(cfg):
    return dict(
        source_sha256=fingerprint(),
        runner=digest(Path(__file__)),
        cohort=digest(LOCK),
        loader=digest(Path("scripts/public_models.py")),
        grader=digest(Path("scripts/score_public.py")),
        baseline=digest(Path("reports/public_models/results.json")),
        variant=TRACK,
        config=asdict(cfg),
    )


def verify_task(entry, task):
    if digest(task / "objective.json") != entry["objective_hash"]:
        raise ValueError("Objective changed")
    with connect(task / "inputs.duckdb") as db:
        if sorted(r[0] for r in db.execute("show tables").fetchall()) != entry["deps"]:
            raise ValueError("Unexpected input")
    files = {
        f.relative_to(task / "project").as_posix() for f in (task / "project").rglob("*") if f.is_file()
    }
    if files != {"dbt_project.yml", "models/schema.yml"}:
        raise ValueError("Unexpected project file")


def infer():
    cfg, key = configuration()
    lock = load(LOCK)
    if release(cfg) != load(FREEZE) or asdict(cfg) != lock["policy"]["config"]:
        raise ValueError("Release mismatch")
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for e in lock["cases"]:
        name = e["name"]
        task = ROOT / "tasks" / name
        dest = ROOT / TRACK / name
        state = dest / "checkpoint.json"
        if state.exists() and load(state)["status"] not in ("running", "paused"):
            continue
        verify_task(e, task)
        result = solve(
            "public-grounded",
            name,
            load(task / "objective.json"),
            task / "project",
            task / "inputs.duckdb",
            dest,
            TRACK,
            client,
        )
        print(name, result["status"], len(result["history"]), round(result["duration"], 2), flush=True)
        if result["status"] == "paused":
            return


if __name__ == "__main__":
    if sys.argv[1:] == ["freeze"] and not FREEZE.exists() and not (ROOT / TRACK).exists():
        save(FREEZE, release(configuration()[0]))
    elif sys.argv[1:] == ["infer"]:
        infer()
    else:
        raise SystemExit("Expected freeze (once) or infer")

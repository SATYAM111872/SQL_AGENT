"""Paired, alternating-order single proposals followed by offline type verification."""

import sys
from pathlib import Path

from check_freeze import digest
from grounded_study import verify_task
import prepare_prospective as cohort
import planning_study as generation
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.planning.generate import generate
from sql_engineering_agent.planning.types import apply
from sql_engineering_agent.provider import configuration, Gemini, Ledger, Config

LOCK = Path("configs/planning_release.json")
ARMS = ("control", "planned")


def freeze_files():
    files = [
        Path(__file__),
        Path(cohort.__file__),
        generation.LOCK,
        cohort.LOCK,
        cohort.POOL,
        Path("src/sql_engineering_agent/planning/types.py"),
        Path("docs/planning_protocol.md"),
    ]
    return {p.name: digest(p) for p in files}


def cases(group):
    if group == "dev":
        yield from generation.tasks()
    elif group == "holdout":
        for e in load(cohort.LOCK)["cases"]:
            slug = e["repo"].split("/")[1]
            yield group, e, cohort.ROOT / slug, cohort.ROOT / "sources" / slug
    else:
        raise ValueError("Unknown cohort")


def paths(label, root, name, arm):
    archived = label != "holdout" and arm == "control"
    return root / ("grounded" if archived else arm) / name, root / ("typed_" + arm) / name, archived


def verify(cfg):
    generation.check(cfg)
    if load(LOCK) != freeze_files():
        raise ValueError("Policy changed")


def complete(folder):
    checkpoint = folder / "checkpoint.json"
    return checkpoint.exists() and load(checkpoint)["status"] in ("passed", "failed")


def infer():
    cfg, key = configuration()
    verify(cfg)
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for i, (_, e, root, project) in enumerate(cases("holdout")):
        name = e["name"]
        task = root / "tasks" / name
        verify_task(e, task)
        for arm in ARMS[::-1] if i % 2 else ARMS:
            dest = root / arm / name
            if complete(dest):
                continue
            state = generate(
                project, task, name, dest, client, arm + "-" + project.name, control=arm == "control"
            )
            print(i + 1, arm, state["status"], flush=True)
            if state["status"] == "paused":
                return


def typed(group):
    cfg = Config(**load(generation.LOCK)["config"])
    verify(cfg)
    todo = list(cases(group))
    if not all(
        complete(paths(label, root, e["name"], arm)[0]) for label, e, root, _ in todo for arm in ARMS
    ):
        raise ValueError("Incomplete pair")
    for i, (label, e, root, project) in enumerate(todo):
        name = e["name"]
        task = root / "tasks" / name
        verify_task(e, task)
        for arm in ARMS:
            prior, dest, first = paths(label, root, name, arm)
            if not (dest / "decision.json").exists():
                apply(project, task, name, prior, dest, cfg, first)
        print("Checked pair", i + 1, flush=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["freeze"] and not LOCK.exists() and not any(cohort.ROOT.rglob("checkpoint.json")):
        generation.check(configuration()[0])
        save(LOCK, freeze_files())
    elif args == ["infer"]:
        infer()
    elif len(args) == 2 and args[0] == "types":
        typed(args[1])
    else:
        raise SystemExit("Expected freeze, infer or types {dev,holdout}")

"""Replay type selection on the same pre-cast SQL for all prior cohorts without a model call."""

import sys
from pathlib import Path
import context_trial as trial
from sql_engineering_agent.agent import load
from sql_engineering_agent.provider import Config
from sql_engineering_agent.semantics.policy import review

OUT = Path("reports/context/width.json")


def cases():
    for group in ("dev", "holdout"):
        for _, e, root, project in trial.prior.cases(group):
            name = e["name"]
            yield (
                group,
                e,
                root,
                project,
                root / "tasks" / name,
                root / "planned" / name,
                root / "width_checked" / name,
            )
    for pair in trial.schedule(trial.cohort.cases()):
        for job in pair:
            e, root, project = job
            folder = trial.task_path(job)
            chosen = folder / ("revision" if load(folder / "decision.json")["accepted"] else "initial")
            yield "context", e, root, project, folder / "task", chosen, folder / "width_checked"


def run():
    cfg = Config(**load(trial.prior.generation.LOCK)["config"])
    trial.verify(cfg)
    for i, (_, e, _, project, task, base, dest) in enumerate(cases()):
        if not (dest / "decision.json").exists():
            audit = review(project, task, e["name"], base, dest, cfg)
            if audit["wanted"] or audit["conflicts"]:
                print(i + 1, e["name"], audit["reason"], len(audit["conflicts"]), flush=True)


if __name__ == "__main__":
    if sys.argv[1:]:
        raise SystemExit("Expected no arguments")
    run()

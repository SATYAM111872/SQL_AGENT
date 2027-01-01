"""Offline only. Never permit an evaluated target file as an example in this replay."""

from collections import defaultdict

import replication
import review_width
from sql_engineering_agent.agent import load
from sql_engineering_agent.provider import Config
from sql_engineering_agent.repository import project_root, SAFE
from sql_engineering_agent.review.evidence import paths
from sql_engineering_agent.semantics.currency import apply_money


def cases():
    yield from review_width.cases()
    for pair in replication.schedule():
        for job in pair:
            e, root, source = job
            folder = replication.trial.task_path(job)
            yield "replication", e, root, source, folder / "task", folder / "initial", folder / "types"


def jobs(broad=False):
    entries = list(cases())
    hidden = defaultdict(set)
    for _, e, _, _, _, _, _ in entries:
        hidden[e["repo"]].add(e["name"].casefold())
    for group, e, root, source, task, base, width in entries:
        name = e["name"]
        folder = root / ("money" if broad else "money_staging") / name
        project = project_root(source.resolve())
        selected = width / "candidate" if load(width / "decision.json")["accepted"] else base
        examples = [
            f.stem
            for f in paths(project, "models")
            if f.suffix == ".sql"
            and SAFE.fullmatch(f.stem)
            and f.stem.casefold() not in hidden[e["repo"]]
        ]
        yield group, e, root, source, task, project, examples, selected, folder


def run(broad):
    cfg = Config(**load(replication.trial.prior.generation.LOCK)["config"])
    replication.verify(cfg)
    for group, e, _, _, task, project, examples, base, folder in jobs(broad):
        if not (folder / "decision.json").exists():
            result = apply_money(
                project, task, e["name"], examples, base, folder, cfg, broad_replay=broad
            )
            if result["casts"] or result["skipped"]:
                print(
                    group,
                    e["name"],
                    result["reason"],
                    len(result["casts"]),
                    len(result["skipped"]),
                    flush=True,
                )


if __name__ == "__main__":
    run(True)
    run(False)

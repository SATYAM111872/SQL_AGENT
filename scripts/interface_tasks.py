"""Fresh well-documented projects. Use the same public model adapter and checks."""

from pathlib import Path
from unittest.mock import patch
import sys

import context_tasks as loader
from sql_engineering_agent.agent import load

ROOT = Path("runs/interface")
POOL = Path("configs/interface_pool.json")
TASKS = Path("configs/interface_tasks.json")


def prepare():
    with patch.multiple(loader, ROOT=ROOT, POOL=POOL, LOCK=TASKS):
        loader.prepare()
    projects = set()
    prior = set()
    for manifest in [loader.LOCK, Path("configs/replication_tasks.json")]:
        for repo, files in load(manifest)["inputs"].items():
            projects.add(repo.casefold())
            prior.update(files.values())
    for repo, files in load(TASKS)["inputs"].items():
        if repo.casefold() in projects or any(
            h in prior for p, h in files.items() if p.endswith((".sql", ".csv"))
        ):
            raise ValueError("Reused source")
        prior.update(h for p, h in files.items() if p.endswith((".sql", ".csv")))


def cases():
    with patch.multiple(loader, ROOT=ROOT, POOL=POOL, LOCK=TASKS):
        yield from loader.cases()


if __name__ == "__main__":
    if sys.argv[1:] == ["prepare"]:
        prepare()
    elif sys.argv[1:] == ["fetch"]:
        with patch.object(loader.base, "POOL", POOL):
            loader.base.fetch()
    else:
        raise SystemExit("Use fetch or prepare")

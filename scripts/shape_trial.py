"""Untouched-project replication of the optional shape pass, without hosted repair."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import sys
import time

import interface_trial as prior
from check_freeze import digest
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.provider import configuration, Gemini, Ledger
from sql_engineering_agent.semantics import shape

POOL = Path("configs/shape_pool.json")
TASKS = Path("configs/shape_tasks.json")
ROOT = Path("runs/shape")
LOCK = Path("configs/shape_release.json")


def prepare():
    with patch.multiple(prior.tasks, ROOT=ROOT, POOL=POOL, TASKS=TASKS):
        prior.tasks.prepare()
    old = load(prior.tasks.TASKS)["inputs"]
    used = {h for files in old.values() for h in files.values()}
    for repo, files in load(TASKS)["inputs"].items():
        if repo in old or any(h in used for k, h in files.items() if k.endswith((".csv", ".sql"))):
            raise ValueError("Previously allocated sources")


def schedule():
    with patch.multiple(prior.tasks, ROOT=ROOT, POOL=POOL, TASKS=TASKS):
        return prior.schedule()


def release():
    files = [
        Path(__file__),
        Path(shape.__file__),
        POOL,
        TASKS,
        prior.LOCK,
        Path("docs/shape_protocol.md"),
    ]
    return dict(
        files={p.name: digest(p) for p in files},
        repair=False,
        pairs=[[e["repo"] + "/" + e["name"] for e, _, _ in group] for group in schedule()],
    )


def verify(cfg):
    prior.verify(cfg)
    if release() != load(LOCK):
        raise ValueError("Policy changed")


def infer():
    cfg, key = configuration()
    verify(cfg)
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    batches = schedule()
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, group in enumerate(batches):
            dest = ROOT / "batches" / str(i)
            if (dest / "done.json").exists():
                continue
            start = time.monotonic()
            items = [prior.prepare(job, "interface") for job in group]
            answers = prior.draft(client, items, dest, "shape-replication")
            created = time.monotonic()
            work = []
            for job, c, raw in zip(group, items, answers, strict=True):
                folder = prior.location(job, "interface")
                first = prior.choose(client, folder, c, raw, "shape-replication", False)
                sql, decision = shape.transform(folder / "task/inputs.duckdb", first, c)
                save(folder / "conventions.json", decision)
                work.append(pool.submit(prior.execute, folder, c, sql, cfg))
            for job in work:
                job.result()
            save(
                dest / "done.json",
                dict(seconds=time.monotonic() - start, generation_seconds=created - start, repairs=0),
            )
            print(i + 1, "/", len(batches), flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["fetch"]:
        with patch.object(prior.tasks.loader.base, "POOL", POOL):
            prior.tasks.loader.base.fetch()
    elif sys.argv[1:] == ["prepare"]:
        prepare()
    elif sys.argv[1:] == ["freeze"] and not LOCK.exists() and not (ROOT / "batches").exists():
        prior.verify(configuration()[0])
        save(LOCK, release())
    elif sys.argv[1:] == ["infer"]:
        infer()
    else:
        raise SystemExit("Use fetch, prepare, freeze or infer")

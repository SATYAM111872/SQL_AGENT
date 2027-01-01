"""Small prospective replication on disjoint projects with the width policy frozen."""

import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import context_trial as trial
import context_tasks as tasks
from check_freeze import digest
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.contextual.runner import request
from sql_engineering_agent.provider import configuration, Gemini, Ledger
from sql_engineering_agent.semantics.policy import review

ROOT = Path("runs/replication")
POOL = Path("configs/replication_pool.json")
TASKS = Path("configs/replication_tasks.json")
LOCK = Path("configs/replication_release.json")
BATCH = ROOT / "batches"


def prepare():
    previous = load(tasks.LOCK)
    with patch.multiple(tasks, ROOT=ROOT, POOL=POOL, LOCK=TASKS):
        tasks.prepare()
    current = load(TASKS)
    history = {h for files in previous["inputs"].values() for h in files.values()}
    for repo, files in current["inputs"].items():
        if repo in previous["repos"] or any(
            h in history for p, h in files.items() if p.endswith((".csv", ".sql"))
        ):
            raise ValueError("Reused source")


def schedule():
    with patch.multiple(tasks, ROOT=ROOT, POOL=POOL, LOCK=TASKS):
        entries = list(tasks.cases())
    entries.sort(key=lambda j: tasks.base.sha((j[0]["repo"] + "/" + j[0]["name"]).encode()))
    remaining = Counter()
    chosen = []
    for job in entries:
        repo = job[0]["repo"]
        if remaining[repo] < 8:
            chosen.append(job)
            remaining[repo] += 1
    pairs = list(trial.schedule(chosen))
    if len(pairs) > 8 or len(chosen) != 16:
        raise ValueError("Unexpected sample size")
    return pairs


def release():
    files = [
        trial.LOCK,
        Path(__file__),
        POOL,
        TASKS,
        Path("docs/replication_protocol.md"),
        Path("src/sql_engineering_agent/semantics/policy.py"),
    ]
    return dict(
        files={p.name: digest(p) for p in files},
        schedule=[[e["repo"] + "/" + e["name"] for e, _, _ in pair] for pair in schedule()],
    )


def verify(cfg):
    trial.verify(cfg)
    if release() != load(LOCK):
        raise ValueError("Release drift")


def run_one(job, ctx, sql, cfg):
    folder = trial.task_path(job)
    trial.initial(job, ctx, sql, cfg)
    if not (folder / "types/decision.json").exists():
        review(job[2], folder / "task", ctx["model"], folder / "initial", folder / "types", cfg)


def infer():
    cfg, key = configuration()
    verify(cfg)
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, pair in enumerate(schedule()):
            dest = BATCH / str(i)
            if (dest / "done.json").exists():
                continue
            start = time.monotonic()
            items = [trial.prepare(job) for job in pair]
            sql = request(client, items, dest, "replication")
            generated = time.monotonic()
            futures = [
                pool.submit(run_one, job, ctx, q, cfg)
                for job, ctx, q in zip(pair, items, sql, strict=True)
            ]
            for f in futures:
                f.result()
            save(
                dest / "done.json",
                dict(repairs=0, seconds=time.monotonic() - start, generation_seconds=generated - start),
            )
            print("Completed pair", i + 1, flush=True)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["fetch"]:
        with patch.object(tasks.base, "POOL", POOL):
            tasks.base.fetch()
    elif args == ["prepare"]:
        prepare()
    elif args == ["freeze"] and not LOCK.exists() and not BATCH.exists():
        trial.verify(configuration()[0])
        save(LOCK, release())
    elif args == ["infer"]:
        infer()
    else:
        raise SystemExit("Use fetch, prepare, freeze or infer")

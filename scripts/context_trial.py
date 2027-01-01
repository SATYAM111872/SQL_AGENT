"""Frozen inference and selection, with no grader imports."""

import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import context_tasks as cohort
import planning_trial as prior
from check_freeze import digest
from grounded_study import verify_task
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.contextual.runner import stage, request, execute, finish, assess
from sql_engineering_agent.provider import configuration, Gemini, Ledger

LOCK = Path("configs/context_release.json")
BATCH = cohort.ROOT / "batches"
REPAIRS = 6


def schedule(entries):
    pending = list(entries)
    while pending:
        counts = Counter(e[0]["repo"] for e in pending)
        pending.sort(key=lambda x: -counts[x[0]["repo"]])
        first = pending.pop(0)
        other = next(
            (
                i
                for i, (e, _, _) in enumerate(pending)
                if e["repo"] != first[0]["repo"] and e["name"] != first[0]["name"]
            ),
            None,
        )
        yield [first] if other is None else [first, pending.pop(other)]


def release():
    files = [
        Path(__file__),
        Path(cohort.__file__),
        cohort.LOCK,
        cohort.POOL,
        prior.LOCK,
        Path("docs/context_protocol.md"),
        *sorted(Path("src/sql_engineering_agent/contextual").glob("*.py")),
    ]
    return dict(
        files={p.name: digest(p) for p in files},
        repair_cap=REPAIRS,
        schedule=[
            [e["repo"] + "/" + e["name"] for e, _, _ in jobs] for jobs in schedule(cohort.cases())
        ],
    )


def verify(cfg):
    prior.verify(cfg)
    if release() != load(LOCK):
        raise ValueError("Release drift")


def task_path(job):
    e, root, _ = job
    return root / "contextual" / e["name"]


def prepare(job):
    e, root, project = job
    folder = task_path(job)
    path = folder / "contract.json"
    source = root / "tasks" / e["name"]
    verify_task(e, source)
    if not path.exists():
        data = stage(source, project, e["name"], folder / "task")
        save(path, data)
    return load(path)


def initial(job, contract, sql, cfg):
    folder = task_path(job)
    path = folder / "initial"
    if (path / "checkpoint.json").exists():
        return assess(path, contract)
    return execute(folder / "task", contract, sql, path, cfg)


def select(job, contract, cfg, fix):
    folder = task_path(job)
    if not (folder / "decision.json").exists():
        decision = finish(job[2], folder, contract, cfg, fix)
        save(folder / "decision.json", decision)


def infer():
    cfg, key = configuration()
    verify(cfg)
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    jobs = list(schedule(cohort.cases()))
    repairs = 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, pair in enumerate(jobs):
            batch = BATCH / str(i)
            if (batch / "done.json").exists():
                repairs += load(batch / "done.json")["repairs"]
                continue
            start = time.monotonic()
            items = [prepare(job) for job in pair]
            sql = request(client, items, batch, "context")
            generated = time.monotonic()
            futures = [
                pool.submit(initial, job, ctx, q, cfg)
                for job, ctx, q in zip(pair, items, sql, strict=True)
            ]
            outcomes = [f.result() for f in futures]
            checked = time.monotonic()
            fixes = [None] * len(items)
            used = 0
            for j, r in enumerate(outcomes):
                if (r["ran"] and not (r["missing"] or r["extra"])) or repairs >= REPAIRS:
                    continue
                # Preserve remaining first proposals even when HTTP retries consume quota.
                if (
                    client.ledger.usage()["remaining"] <= len(jobs) - i + 2
                    and not (batch / f"edit{j}" / "answers.json").exists()
                ):
                    continue
                revised = dict(**items[j], prior_sql=sql[j], problem=r)
                fixes[j] = request(client, [revised], batch / f"edit{j}", f"context-revise-{i}", True)[0]
                repairs += 1
                used += 1
            futures = [
                pool.submit(select, job, ctx, cfg, fix)
                for job, ctx, fix in zip(pair, items, fixes, strict=True)
            ]
            for f in futures:
                f.result()
            save(
                batch / "done.json",
                dict(
                    repairs=used,
                    seconds=time.monotonic() - start,
                    initial_seconds=checked - start,
                    generation_seconds=generated - start,
                ),
            )
            print("Completed batch", i + 1, "of", len(jobs), flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["freeze"] and not LOCK.exists() and not BATCH.exists():
        prior.verify(configuration()[0])
        save(LOCK, release())
        print("Batches", len(release()["schedule"]))
    elif sys.argv[1:] == ["infer"]:
        infer()
    else:
        raise SystemExit("Use freeze or infer")

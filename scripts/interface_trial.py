"""Matched interface study, isolated from the reference grader."""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import context_trial as previous
import interface_tasks as tasks
from check_freeze import digest
from grounded_study import verify_task
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.contextual.runner import stage, request
from sql_engineering_agent.interface.evidence import build
from sql_engineering_agent.interface.runner import draft, choose, run_dbt
from sql_engineering_agent.provider import configuration, Gemini, Ledger

LOCK = Path("configs/interface_release.json")
ARMS = ("baseline", "interface")
REPAIRS = 6


def schedule():
    return list(previous.schedule(tasks.cases()))


def release():
    files = [
        tasks.POOL,
        tasks.TASKS,
        Path(__file__),
        Path(tasks.__file__),
        previous.LOCK,
        Path("docs/interface_protocol.md"),
        *sorted(Path("src/sql_engineering_agent/interface").glob("*.py")),
    ]
    return dict(
        files={p.name: digest(p) for p in files},
        repairs=REPAIRS,
        pairs=[[e["repo"] + "/" + e["name"] for e, _, _ in pair] for pair in schedule()],
    )


def verify(cfg):
    previous.verify(cfg)
    if release() != load(LOCK):
        raise ValueError("Release changed")


def location(job, arm):
    e, root, _ = job
    return root / arm / e["name"]


def prepare(job, arm):
    e, root, source = job
    name = e["name"]
    folder = location(job, arm)
    task = root / "tasks" / name
    verify_task(e, task)
    target = folder / "contract.json"
    if not target.is_file():
        info = stage(task, source, name, folder / "task")
        save(target, build(source, info) if arm == "interface" else info)
    return load(target)


def execute(folder, contract, sql, cfg):
    if not (folder / "execution.json").exists():
        run_dbt(folder, contract, sql, cfg)


def infer():
    cfg, key = configuration()
    verify(cfg)
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    pairs = schedule()
    repairs = 0
    with ThreadPoolExecutor(max_workers=2) as pool:
        for i, pair in enumerate(pairs):
            for arm in ARMS[::-1] if i % 2 else ARMS:
                batch = tasks.ROOT / "batches" / arm / str(i)
                if (batch / "done.json").exists():
                    repairs += load(batch / "done.json")["repairs"]
                    continue
                start = time.monotonic()
                contexts = [prepare(job, arm) for job in pair]
                run = "evidence-" + arm
                generate = draft if arm == "interface" else request
                answers = generate(client, contexts, batch, run)
                created = time.monotonic()
                edits = 0
                futures = []
                for job, info, sql in zip(pair, contexts, answers, strict=True):
                    folder = location(job, arm)
                    if arm == "interface":
                        sql = choose(
                            client,
                            folder,
                            info,
                            sql,
                            run + "-" + job[2].name + "-" + info["model"],
                            allow_repair=repairs < REPAIRS or (folder / "repair/answers.json").exists(),
                        )
                        if load(folder / "selection.json")["revision"] is not None:
                            edits += 1
                            repairs += 1
                    futures.append(pool.submit(execute, folder, info, sql, cfg))
                for future in futures:
                    future.result()
                save(
                    batch / "done.json",
                    dict(
                        seconds=time.monotonic() - start,
                        generation_seconds=created - start,
                        repairs=edits,
                    ),
                )
                print(i + 1, "/", len(pairs), arm, flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["freeze"] and not LOCK.exists() and not (tasks.ROOT / "batches").exists():
        previous.verify(configuration()[0])
        save(LOCK, release())
    elif sys.argv[1:] == ["infer"]:
        infer()
    else:
        raise SystemExit("Use freeze or infer")

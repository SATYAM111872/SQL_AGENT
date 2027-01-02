"""Rebuild development variants from saved predictions with no hosted calls or references."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path
import time

import interface_trial as trial
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.contextual.runner import execute
from sql_engineering_agent.semantics import shape
from sql_engineering_agent.provider import Config

POLICIES = {"projection": (True, False), "types": (False, True), "combined": (True, True)}
POLICY = Path(shape.__file__)


def jobs():
    for pair in trial.schedule():
        yield from pair


def replay(job, cfg):
    e, root, _ = job
    name = e["name"]
    trial.verify_task(e, root / "tasks" / name)
    base = trial.location(job, "interface")
    contract = load(base / "contract.json")
    original = load(base / "initial/prediction.json")[f"models/{name}.sql"]
    folder = base / "shape"
    folder.mkdir(exist_ok=True)
    info = {}
    for key, (extend, types) in POLICIES.items():
        start = time.monotonic()
        sql, action = shape.transform(base / "task/inputs.duckdb", original, contract, extend, types)
        duration = time.monotonic() - start
        ident = hashlib.sha256(sql.encode()).hexdigest()[:24]
        dest = folder / ident
        if action["accepted"]:
            if not (dest / "execution.json").exists():
                started = time.monotonic()
                result = execute(base / "task", contract, sql, dest, cfg)
                save(
                    dest / "execution.json", dict(ran=result["ran"], seconds=time.monotonic() - started)
                )
            run = load(dest / "execution.json")
            duration += run["seconds"]
            if not run["ran"]:
                action.update(accepted=False, reason="failed_execution")
        info[key] = dict(**action, seconds=duration, ident=ident)
    save(folder / "decisions.json", dict(policy=trial.digest(POLICY), actions=info))


if __name__ == "__main__":
    cfg = Config(**load(trial.previous.prior.generation.LOCK)["config"])
    trial.verify(cfg)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda job: replay(job, cfg), jobs()))

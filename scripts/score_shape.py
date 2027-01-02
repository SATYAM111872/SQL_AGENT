"""Grade the frozen staging and projection replication and replay its input proposals."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import tempfile

import shape_trial as trial
import score_public
from check_freeze import digest
from interface_effects import answer
from score_context import stats, cost
from score_grounded import paired, project
from score_interface import usage
from score_planning import grade, validate
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.contextual.runner import execute, sql_file
from sql_engineering_agent.interface.preflight import check
from sql_engineering_agent.provider import Config


OUT = Path("reports/interface/replication.json")
BATCH = trial.ROOT / "batches"


def replay(job, index, cfg):
    e, root, _ = job
    name = e["name"]
    trial.prior.verify_task(e, root / "tasks" / name)
    folder = trial.prior.location(job, "interface")
    c = load(folder / "contract.json")
    raw = answer(BATCH / str(index), name)
    db = folder / "task/inputs.duckdb"
    first, initial = check(db, raw, c)
    if load(folder / "selection.json") != dict(first=initial, revision=None, accepted=False):
        raise ValueError("Unexpected repair")
    sql, action = trial.shape.transform(db, first, c)
    if action != load(folder / "conventions.json"):
        raise ValueError("Changed decision")
    selected = folder / "initial"
    if (selected / "prediction.json").exists() and load(selected / "prediction.json") != {
        f"models/{name}.sql": sql_file(sql)
    }:
        raise ValueError("Changed SQL")
    original = selected
    if action["accepted"]:
        original = folder / "replay"
        if not (original / "checkpoint.json").exists():
            execute(folder / "task", c, first, original, cfg)
    return original, selected, action


def measure(cfg):
    groups = trial.schedule()
    if not all((BATCH / str(i) / "done.json").is_file() for i in range(len(groups))):
        raise ValueError("Incomplete run")
    for repo, files in load(trial.TASKS)["inputs"].items():
        source = trial.ROOT / "sources" / repo.split("/")[1]
        if any(
            trial.prior.tasks.loader.base.sha((source / p).read_bytes()) != h for p, h in files.items()
        ):
            raise ValueError("Source drift")
    batches = [cost(BATCH / str(i)) for i in range(len(groups))]
    jobs = [(i, job) for i, pair in enumerate(groups) for job in pair]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(replay, job, i, cfg) for i, job in jobs]
    rows = []
    for (i, job), future in zip(jobs, futures, strict=True):
        e, root, source = job
        first, final, action = future.result()
        name = e["name"]
        with tempfile.TemporaryDirectory(dir=root) as tmp, project(root, source.parent):
            ref = score_public.materialize(e, Path(tmp))
            rows.append(
                dict(
                    repo=e["repo"],
                    task=name,
                    batch=i,
                    before=grade(first, False, Path(tmp), name, ref),
                    final=grade(final, False, Path(tmp), name, ref),
                    reason=action["reason"],
                    added=len(action["added"]),
                    casts=len(action["casts"]),
                )
            )
    return report(rows, batches)


def report(rows, batches):
    groups = load(trial.LOCK)["pairs"]
    if len(groups) != len(batches) or [(i, k) for i, g in enumerate(groups) for k in g] != [
        (r["batch"], r["repo"] + "/" + r["task"]) for r in rows
    ]:
        raise ValueError("Missing task")
    arms = []
    for stage in ("before", "final"):
        for r in rows:
            validate(dict(**r[stage], requests=0, seconds=0, tokens=0, usd=0), r["task"])
            if (
                min(r["added"], r["casts"]) < 0
                or (r["reason"] == "verified") != bool(r["added"] or r["casts"])
                or r["reason"] != "verified"
                and r["final"] != r["before"]
            ):
                raise ValueError("Change without evidence")
        arms.append([dict(repo=r["repo"], task=r["task"], **r[stage]) for r in rows])
    total = dict(**stats(rows, "final"), **usage(rows, batches, "baseline"))
    total["targets"] = dict(
        strict=total["accuracy"] >= 0.6,
        fields=total["coverage"] >= 0.9,
        compile=total["compiled"] / len(rows) >= 0.95,
        execution=total["ran"] / len(rows) >= 0.9,
        latency=total["mean_seconds"] <= 15,
        cost=total["mean_usd"] < 0.01,
    )
    return dict(
        release=digest(trial.LOCK),
        summary=total,
        before=stats(rows, "before"),
        changes=paired(*arms),
        projects={
            k: stats([r for r in rows if r["repo"] == k], "final")
            for k in sorted({r["repo"] for r in rows})
        },
        cases=rows,
        batches=batches,
    )


if __name__ == "__main__":
    cfg = Config(**load(trial.prior.previous.prior.generation.LOCK)["config"])
    trial.verify(cfg)
    if sys.argv[1:] == ["--verify"]:
        result = load(OUT)
        if result != report(result["cases"], result["batches"]):
            raise ValueError("Report drift")
    elif not sys.argv[1:]:
        result = measure(cfg)
        save(OUT, result)
    else:
        raise SystemExit("Use --verify or no arguments")
    print(result["summary"], result["before"], result["changes"]["lost"])

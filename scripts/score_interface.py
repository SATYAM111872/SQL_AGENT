"""Recompute both policies against the identical, frozen input snapshot after inference."""

import statistics
import sys
import tempfile
from pathlib import Path

import interface_trial as trial
import score_public
from check_freeze import digest
from score_context import stats
from score_grounded import project, paired
from score_planning import grade, validate
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import records
from sql_engineering_agent.interface.preflight import better
from sql_engineering_agent.provider import Config

OUT = Path("reports/interface/results.json")


def measure_batch(index, jobs, arm):
    folder = trial.tasks.ROOT / "batches" / arm / str(index)
    timing = load(folder / "done.json")
    files = [folder / "trace.jsonl"] + [trial.location(job, arm) / "repair/trace.jsonl" for job in jobs]
    trace = [t for f in files if f.exists() for t in records(f)]
    success = [t for t in trace if t["event"] == "model_completed" and not t.get("error")]
    if len(success) != 1 + timing["repairs"]:
        raise ValueError("Unexpected generation count")
    return dict(
        **timing,
        requests=sum(t["event"] == "model_requested" for t in trace),
        tokens=sum(t["input"] + t["output"] for t in success),
        usd=sum(t["cost"] for t in success),
    )


def measure(job, index):
    e, root, source = job
    name = e["name"]
    row = dict(repo=e["repo"], task=name, batch=index)
    trial.verify_task(e, root / "tasks" / name)
    with tempfile.TemporaryDirectory(dir=root) as tmp, project(root, source.parent):
        expected = score_public.materialize(e, Path(tmp))
        for arm in trial.ARMS:
            folder = trial.location(job, arm)
            row[arm] = grade(folder / "initial", False, Path(tmp), name, expected)
            if row[arm]["ran"] != load(folder / "execution.json")["ran"]:
                raise ValueError("Execution mismatch")
        audit = load(trial.location(job, "interface") / "selection.json")
        if audit["accepted"] != (
            audit["revision"] is not None and better(audit["first"], audit["revision"])
        ):
            raise ValueError("Wrong decision")
        selected = audit["revision"] if audit["accepted"] else audit["first"]
        row.update(
            issues=len(audit["first"]["issues"]),
            revised=audit["revision"] is not None,
            accepted=audit["accepted"],
            remaining=len(selected["issues"]),
            casts=len(selected["casts"]),
            aliases=len(selected["aliases"]),
        )
    return row


def usage(rows, costs, arm):
    totals = {k: sum(r[k] for r in costs) for k in ("seconds", "repairs", "requests", "tokens", "usd")}
    if totals["repairs"] > trial.REPAIRS or (arm == "baseline" and totals["repairs"]):
        raise ValueError("Repair cap exceeded")
    for i, c in enumerate(costs):
        attempted = sum(row["revised"] for row in rows if row["batch"] == i) if arm == "interface" else 0
        if (
            c["requests"] < 1 + c["repairs"]
            or c["repairs"] != attempted
            or not c["seconds"] >= c["generation_seconds"] >= 0
            or c["tokens"] < 0
            or c["usd"] < 0
        ):
            raise ValueError("Batch accounting mismatch")
    times = [costs[r["batch"]]["seconds"] for r in rows]
    return dict(
        **totals,
        mean_seconds=statistics.mean(times),
        median_seconds=statistics.median(times),
        throughput_seconds=totals["seconds"] / len(rows),
        mean_usd=totals["usd"] / len(rows),
    )


def report(rows, batches):
    pairs = load(trial.LOCK)["pairs"]
    ids = [(i, name) for i, pair in enumerate(pairs) for name in pair]
    if ids != [(r["batch"], r["repo"] + "/" + r["task"]) for r in rows] or len(ids) != len(
        set(name for _, name in ids)
    ):
        raise ValueError("Cohort mismatch")
    summaries = {}
    arms = []
    projects = sorted({r["repo"] for r in rows})
    repos = {name: {} for name in projects}
    for arm in trial.ARMS:
        if len(batches[arm]) != len(pairs):
            raise ValueError("Missing batches")
        for r in rows:
            validate(dict(**r[arm], requests=0, tokens=0, usd=0, seconds=0), r["task"])
            if r[arm]["changed_files"] not in ([], [f"models/{r['task']}.sql"]):
                raise ValueError("Changed unrelated files")
            if (
                r["revised"]
                and not r["issues"]
                or r["accepted"]
                and not r["revised"]
                or not r["accepted"]
                and r["remaining"] != r["issues"]
                or min(r[k] for k in ("issues", "remaining", "casts", "aliases")) < 0
            ):
                raise ValueError("Unsupported revision")
        arms.append([dict(repo=r["repo"], task=r["task"], **r[arm]) for r in rows])
        summary = dict(**stats(rows, arm), **usage(rows, batches[arm], arm))
        summary["targets"] = dict(
            strict=summary["accuracy"] >= 0.60,
            fields=summary["coverage"] >= 0.90,
            compile=summary["compiled"] / len(rows) >= 0.95,
            execution=summary["ran"] / len(rows) >= 0.90,
            latency=summary["mean_seconds"] <= 15,
            cost=summary["mean_usd"] < 0.01,
        )
        summaries[arm] = summary
        for name in projects:
            repos[name][arm] = stats([r for r in rows if r["repo"] == name], arm)
    actions = {
        k: sum(r[k] for r in rows)
        for k in ("issues", "revised", "accepted", "remaining", "casts", "aliases")
    }
    return dict(
        release=digest(trial.LOCK),
        summary=summaries,
        changes=paired(*arms),
        actions=actions,
        projects=repos,
        batches=batches,
        cases=rows,
    )


def run(verify):
    trial.verify(Config(**load(trial.previous.prior.generation.LOCK)["config"]))
    if verify:
        result = load(OUT)
        if result != report(result["cases"], result["batches"]):
            raise ValueError("Report drift")
    else:
        pairs = trial.schedule()
        if not all(
            (trial.tasks.ROOT / "batches" / arm / str(i) / "done.json").is_file()
            for arm in trial.ARMS
            for i in range(len(pairs))
        ):
            raise ValueError("Finish both arms before scoring")
        for repo, files in load(trial.tasks.TASKS)["inputs"].items():
            src = trial.tasks.ROOT / "sources" / repo.split("/")[1]
            if any(
                trial.tasks.loader.base.sha((src / key).read_bytes()) != h for key, h in files.items()
            ):
                raise ValueError("Source drift")
        costs = {
            arm: [measure_batch(i, pair, arm) for i, pair in enumerate(pairs)] for arm in trial.ARMS
        }
        results = [measure(job, i) for i, pair in enumerate(pairs) for job in pair]
        result = report(results, costs)
        OUT.parent.mkdir(exist_ok=True)
        save(OUT, result)
    print(result["summary"], result["actions"])


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--verify"]):
        raise SystemExit("Expected --verify or no arguments")
    run(bool(sys.argv[1:]))

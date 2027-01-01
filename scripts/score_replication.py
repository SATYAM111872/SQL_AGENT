"""Verify the supplementary trial against the same independent public model grader."""

import sys
import tempfile
import statistics
from pathlib import Path

import replication as study
import score_public
from check_freeze import digest
from score_context import stats, cost
from score_planning import grade, validate
from score_grounded import paired, project
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.provider import Config

OUT = Path("reports/context/replication.json")


def evaluate(job, index):
    entry, root, source = job
    name = entry["name"]
    dest = study.trial.task_path(job)
    audit = load(dest / "types/decision.json")
    selected = dest / ("types/candidate" if audit["accepted"] else "initial")
    if load(selected / "prediction.json") != load(dest / "types/selected.json"):
        raise ValueError("Selection mismatch")
    study.trial.verify_task(entry, root / "tasks" / name)
    with tempfile.TemporaryDirectory(dir=root) as tmp, project(root, source.parent):
        ref = score_public.materialize(entry, Path(tmp))
        initial = grade(dest / "initial", False, Path(tmp), name, ref)
        final = grade(selected, False, Path(tmp), name, ref) if audit["accepted"] else initial
    return dict(
        repo=entry["repo"],
        task=name,
        batch=index,
        held=len(audit["conflicts"]),
        casts=len(audit["casts"]) if audit["accepted"] else 0,
        initial=initial,
        final=final,
    )


def summarize(cases, batches):
    schedule = load(study.LOCK)["schedule"]
    if len(batches) != len(schedule) or [(c["batch"], c["repo"] + "/" + c["task"]) for c in cases] != [
        (i, k) for i, b in enumerate(schedule) for k in b
    ]:
        raise ValueError("Incomplete cohort")
    for case in cases:
        if not case["casts"] and case["initial"] != case["final"]:
            raise ValueError("Unverified change")
        for k in ("initial", "final"):
            validate(dict(**case[k], tokens=0, requests=1, seconds=0, usd=0), case["task"])

    def rows(k):
        return [dict(repo=c["repo"], task=c["task"], **c[k]) for c in cases]

    usage = {k: sum(b[k] for b in batches) for k in ("seconds", "usd", "tokens", "requests")}
    if any(b["repairs"] or b["requests"] < 1 for b in batches):
        raise ValueError("Unexpected requests")
    usage["mean_seconds"] = statistics.mean(batches[c["batch"]]["seconds"] for c in cases)
    return dict(
        release=digest(study.LOCK),
        initial=stats(cases, "initial"),
        final=stats(cases, "final"),
        changes=paired(rows("initial"), rows("final")),
        usage=usage,
        cases=cases,
        batches=batches,
    )


def run(verify):
    study.verify(Config(**load(study.trial.prior.generation.LOCK)["config"]))
    if verify:
        result = load(OUT)
        if result != summarize(result["cases"], result["batches"]):
            raise ValueError("Report drift")
    else:
        pairs = study.schedule()
        if not all((study.BATCH / str(i) / "done.json").exists() for i in range(len(pairs))):
            raise ValueError("Finish inference first")
        for repo, files in load(study.TASKS)["inputs"].items():
            root = study.ROOT / "sources" / repo.split("/")[1]
            if any(study.tasks.base.sha((root / key).read_bytes()) != h for key, h in files.items()):
                raise ValueError("Source drift")
        cases = [evaluate(job, i) for i, pair in enumerate(pairs) for job in pair]
        result = summarize(cases, [cost(study.BATCH / str(i)) for i in range(len(pairs))])
        save(OUT, result)
    for k in ("initial", "final", "usage"):
        print(k, result[k])


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--verify"]):
        raise SystemExit("Use --verify for consistency checks")
    run(bool(sys.argv[1:]))

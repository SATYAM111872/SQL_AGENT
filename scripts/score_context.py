"""Offline grading after closing the whole cohort. Never read references to select candidates."""

import statistics
import sys
import tempfile
from collections import Counter
from pathlib import Path

import context_trial as trial
import score_public
from check_freeze import digest
from score_grounded import paired, project
from score_planning import grade, METRICS, validate
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.contextual.runner import improve
from sql_engineering_agent.dataset import records
from sql_engineering_agent.provider import Config
from sql_engineering_agent.repository import document

OUT = Path("reports/context")
STAGES = ("initial", "selected", "final")


def cost(batch):
    events = [event for path in sorted(batch.rglob("trace.jsonl")) for event in records(path)]
    completed = [e for e in events if e["event"] == "model_completed" and not e.get("error")]
    times = load(batch / "done.json")
    if len(completed) != 1 + times["repairs"]:
        raise ValueError("Missing response trace")
    return dict(
        **times,
        requests=sum(e["event"] == "model_requested" for e in events),
        tokens=sum(e["input"] + e["output"] for e in completed),
        usd=sum(e["cost"] for e in completed),
    )


def assess(job, i):
    e, root, context = job
    name = e["name"]
    folder = trial.task_path(job)
    task = root / "tasks" / name
    trial.verify_task(e, task)
    columns = document(task / "project/models/schema.yml")["models"][0]["columns"]
    choice = load(folder / "decision.json")
    audit = load(folder / "types/decision.json")
    edited = choice["revised"] is not None
    if choice["accepted"] != (edited and improve(choice["before"], choice["revised"])):
        raise ValueError("Repair mismatch")
    original = folder / ("revision" if choice["accepted"] else "initial")
    chosen = folder / "types/candidate" if audit["accepted"] else original
    if choice["typed"] != audit["accepted"] or load(folder / "selected.json") != load(
        chosen / "prediction.json"
    ):
        raise ValueError("Changed selection")
    with tempfile.TemporaryDirectory(dir=root) as d, project(root, context.parent):
        tmp = Path(d)
        ref = score_public.materialize(e, tmp)
        first = grade(folder / "initial", False, tmp, name, ref)
        revision = grade(folder / "revision", False, tmp, name, ref) if edited else None
        before = revision if choice["accepted"] else first
        final = grade(chosen, False, tmp, name, ref) if audit["accepted"] else before
    return dict(
        repo=e["repo"],
        task=name,
        batch=i,
        published=len(columns),
        description_chars=sum(len(str(c.get("description") or "")) for c in columns),
        initial=first,
        revised=revision,
        accepted=choice["accepted"],
        selected=before,
        casts=len(audit["casts"]) if audit["accepted"] else 0,
        final=final,
    )


def validate_case(c):
    for k in STAGES + ("revised",):
        if c[k] is not None:
            validate({**c[k], "requests": 1, "tokens": 0, "usd": 0, "seconds": 0}, c["task"])
    if c["selected"] != c["revised" if c["accepted"] else "initial"]:
        raise ValueError("Revision mismatch")
    if not c["casts"] and c["selected"] != c["final"]:
        raise ValueError("Unexpected changes")
    if c["casts"] and (
        not c["final"]["ran"]
        or any(c["selected"][k] != c["final"][k] for k in ("changed_files", "missing", "extra"))
    ):
        raise ValueError("Cast changed projection")


def stats(cases, stage):
    rows = [x[stage] for x in cases]
    total = {k: sum(r[k] for r in rows) for k in METRICS}
    return dict(
        scheduled=len(rows),
        attempted=len(rows),
        graded=len(rows),
        upstream_credit=None,
        **total,
        changed=sum(bool(r["changed_files"]) for r in rows),
        accuracy=total["strict"] / len(rows),
        coverage=total["covered"] / total["expected"],
    )


def summarize(cases, batches):
    schedule = trial.release()["schedule"]
    expected = [(i, name) for i, jobs in enumerate(schedule) for name in jobs]
    if [(r["batch"], r["repo"] + "/" + r["task"]) for r in cases] != expected or len(batches) != len(
        schedule
    ):
        raise ValueError("Incomplete cohort")
    for c in cases:
        validate_case(c)
    for i, b in enumerate(batches):
        if (
            b["repairs"] != sum(c["revised"] is not None for c in cases if c["batch"] == i)
            or b["requests"] < 1 + b["repairs"]
            or not b["seconds"] >= b["initial_seconds"] >= b["generation_seconds"] >= 0
        ):
            raise ValueError("Request or time mismatch")
    usage = {k: sum(b[k] for b in batches) for k in ("requests", "tokens", "usd", "seconds", "repairs")}
    if usage["repairs"] > trial.REPAIRS:
        raise ValueError("Too many revisions")
    latency = [batches[c["batch"]]["seconds"] for c in cases]
    usage.update(
        mean_seconds=statistics.mean(latency),
        median_seconds=statistics.median(latency),
        throughput_seconds=usage["seconds"] / len(cases),
        accepted=sum(c["accepted"] for c in cases),
        casts=sum(c["casts"] for c in cases),
    )
    results = {k: stats(cases, k) for k in STAGES}
    grouped = {
        repo: [c for c in cases if c["repo"] == repo] for repo in sorted({c["repo"] for c in cases})
    }
    density = {
        repo: sum(x["description_chars"] for x in records) / max(1, sum(x["published"] for x in records))
        for repo, records in grouped.items()
    }
    splits = {
        label: [c for c in cases if (density[c["repo"]] >= 10) == rich]
        for label, rich in (("detailed", True), ("sparse", False))
    }

    def rows(stage):
        return [dict(repo=c["repo"], task=c["task"], **c[stage]) for c in cases]

    changes = {
        a + "_to_" + b: paired(rows(a), rows(b))
        for a, b in [("initial", "selected"), ("selected", "final"), ("initial", "final")]
    }
    failures = Counter()
    for r in rows("final"):
        if not r["strict"]:
            k = (
                "execution"
                if not r["ran"]
                else "names"
                if r["missing"] or r["extra"]
                else "types"
                if r["wrong_types"]
                else "rows"
            )
            failures[k] += 1
    return dict(
        release=digest(trial.LOCK),
        summary=results,
        usage=usage,
        changes=changes,
        failures=dict(failures),
        repositories={k: stats(v, "final") for k, v in grouped.items()},
        documentation={k: stats(v, "final") for k, v in splits.items() if v},
        batches=batches,
        cases=cases,
    )


def run(verify):
    cfg = Config(**load(trial.prior.generation.LOCK)["config"])
    trial.verify(cfg)
    path = OUT / "results.json"
    if verify:
        report = load(path)
        if report != summarize(report["cases"], report["batches"]):
            raise ValueError("Report drift")
    else:
        schedule = list(trial.schedule(trial.cohort.cases()))
        if not all((trial.BATCH / str(i) / "done.json").exists() for i in range(len(schedule))):
            raise ValueError("Finish all selections first")
        manifest = load(trial.cohort.LOCK)
        for repo, files in manifest["inputs"].items():
            source = trial.cohort.ROOT / "sources" / repo.split("/")[1]
            if any(
                trial.cohort.base.sha((source / name).read_bytes()) != h for name, h in files.items()
            ):
                raise ValueError("Source drift")
        batches = [cost(trial.BATCH / str(i)) for i in range(len(schedule))]
        cases = [assess(job, i) for i, group in enumerate(schedule) for job in group]
        report = summarize(cases, batches)
        OUT.mkdir(exist_ok=True)
        save(path, report)
    for k in ("summary", "failures", "usage", "documentation"):
        print(k, report[k])


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--verify"]):
        raise SystemExit("Use --verify for offline consistency checks")
    run(bool(sys.argv[1:]))

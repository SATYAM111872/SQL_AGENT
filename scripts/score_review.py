"""Grade only completed reviews and retain the cost of rejected proposals."""

from pathlib import Path
import shutil
import sys
import tempfile

import review_study as experiment
import score_public
from score_grounded import project, paired
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import records
from sql_engineering_agent.provider import Config

OUT = Path("reports/review")
LABELS = ("paired", "transfer")


def assess(e, root, prior):
    name = e["name"]
    base = root / "grounded" / name
    review = root / "review" / name
    audit = load(review / "review.json")
    candidate = review / "candidate"
    selected = candidate if audit["accepted"] else base
    if load(review / "selected.json") != load(selected / "prediction.json"):
        raise ValueError("Selection mismatch")
    trace = list(records(candidate / "trace.jsonl")) if audit["attempted"] else []
    with tempfile.TemporaryDirectory(dir=review) as d:
        tmp = Path(d)
        expected = score_public.materialize(e, tmp)

        def grade(folder):
            state = load(folder / "checkpoint.json")
            if state["status"] not in ("passed", "failed"):
                raise ValueError("Incomplete execution")
            row = state["history"][state["best"]] if state["best"] >= 0 else {}

            def ok(command):
                return any(
                    s["command"] == command
                    and s["code"] == 0
                    and s["nodes"].get("model.reconstruct." + name) == "success"
                    for s in row.get("steps", [])
                )

            actual = None
            if ok("run") and row.get("changed_files") == [f"models/{name}.sql"]:
                actual = tmp / "inputs.duckdb"
                shutil.copyfile(folder / "prediction.duckdb", actual)
            return dict(
                ran=ok("run"),
                compiled=ok("compile"),
                changed_files=row.get("changed_files", []),
                **score_public.compare(expected, actual, name),
            )

        before = grade(base)
        if any(before[k] != prior[k] for k in before):
            raise ValueError("Archived baseline changed: " + name)
        after = grade(candidate) if audit["attempted"] else None
    final = after if audit["accepted"] else before
    return dict(
        repo=e["repo"],
        task=name,
        decision=audit["decision"],
        attempted_edit=audit["attempted"],
        accepted=audit["accepted"],
        before=before["strict"],
        before_covered=before["covered"],
        proposal_strict=after["strict"] if after else None,
        issues=len(audit["issues"]),
        required_by_consumers=len(audit["interface"]["consumers"]),
        requests=sum(t["event"] == "model_requested" for t in trace),
        tokens=sum(
            t.get("input", 0) + t.get("output", 0) for t in trace if t["event"] == "model_completed"
        ),
        usd=sum(t.get("cost", 0) for t in trace),
        seconds=audit["seconds"],
        **final,
    )


def report(cases, baseline):
    old = baseline["cases"]
    diff = paired(old, cases)
    for prior, c in zip(old, cases, strict=True):
        if (c["before"], c["before_covered"]) != (prior["strict"], prior["covered"]):
            raise ValueError("Prior mismatch")
        if c["accepted"] != (c["decision"] == "accepted") or c["attempted_edit"] != (
            c["proposal_strict"] is not None
        ):
            raise ValueError("Review mismatch")
        if c["accepted"] and c["strict"] != c["proposal_strict"]:
            raise ValueError("Invalid selection")
        if not c["accepted"] and any(
            c[k] != prior[k]
            for k in ("strict", "covered", "ran", "compiled", "missing", "extra", "wrong_types")
        ):
            raise ValueError("Rejected candidate changed results")
        if c["covered"] + c["missing"] + c["wrong_types"] != c["expected"]:
            raise ValueError("Column mismatch")
        if c["strict"] and not (
            c["ran"]
            and c["compiled"]
            and c["exact_schema"]
            and c["changed_files"] == ["models/" + c["task"] + ".sql"]
        ):
            raise ValueError("Insufficient evidence")
    sums = {
        k: sum(c[k] for c in cases)
        for k in (
            "attempted_edit",
            "accepted",
            "before",
            "before_covered",
            "strict",
            "compiled",
            "ran",
            "covered",
            "expected",
            "exact_schema",
            "missing",
            "extra",
            "wrong_types",
            "requests",
            "tokens",
            "seconds",
            "usd",
        )
    }
    n = len(cases)
    total = dict(
        scheduled=n,
        attempted=n,
        graded=n,
        upstream_credit=None,
        **sums,
        flagged=sum(c["issues"] > 0 for c in cases),
        end_to_end_mean_seconds=(sums["seconds"] + baseline["summary"]["seconds"]) / n,
        end_to_end_mean_usd=(sums["usd"] + baseline["summary"]["usd"]) / n,
    )
    return dict(summary=total, changes=diff, cases=cases)


def run(verify):
    frozen = load(experiment.LOCK)
    if frozen != experiment.manifest(Config(**frozen["config"])):
        raise ValueError("Review policy changed")
    todo = list(experiment.tasks())
    if not verify:
        for _, e, root, _ in todo:
            if not (root / "review" / e["name"] / "selected.json").is_file():
                raise ValueError("Complete both runs first")
    for label in LABELS:
        path = OUT / (label + ".json")
        baseline = load(Path("reports/grounded") / path.name)
        if verify:
            saved = load(path)
            if report(saved["cases"], baseline) != saved:
                raise ValueError("Summary mismatch")
        else:
            results = []
            entries = [x for x in todo if x[0] == label]
            for (_, e, root, context), prior in zip(entries, baseline["cases"], strict=True):
                with project(root, context.parent):
                    results.append(assess(e, root, prior))
            saved = report(results, baseline)
            save(path, saved)
        print(label, saved["summary"], flush=True)


if __name__ == "__main__":
    run("--verify" in sys.argv)

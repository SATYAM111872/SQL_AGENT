"""Development replay of integer-width handling. Select candidates before grading."""

import sys
import tempfile
from pathlib import Path

import review_width
import score_public
from check_freeze import digest
from score_grounded import project, paired
from score_planning import grade, METRICS
from sql_engineering_agent.agent import load, save

GROUPS = ("dev", "holdout", "context")
FILES = [Path("src/sql_engineering_agent/semantics/policy.py"), Path("scripts/review_width.py")]


def originals(group):
    if group == "context":
        return load(Path("reports/context/results.json"))["cases"], "selected", "final"
    return load(Path("reports/planning") / (group + ".json"))["cases"], "B", "D"


def assess(job, original):
    _, e, root, source, _, base, dest = job
    name = e["name"]
    decision = load(dest / "decision.json")
    folder = dest / "candidate" if decision["accepted"] else base
    if load(folder / "prediction.json") != load(dest / "selected.json"):
        raise ValueError("Selection drift")
    result = {k: original[k] for k in METRICS + ("changed_files", "reference_rows")}
    if decision["accepted"]:
        with tempfile.TemporaryDirectory(dir=root) as tmp, project(root, source.parent):
            ref = score_public.materialize(e, Path(tmp))
            if grade(base, False, Path(tmp), name, ref) != result:
                raise ValueError("Original drift")
            result = grade(folder, False, Path(tmp), name, ref)
    return dict(
        task=name,
        repo=e["repo"],
        accepted=decision["accepted"],
        held=len(decision["conflicts"]),
        inferred=len(decision["inferred"]),
        seconds=decision["seconds"],
        **result,
    )


def summarize(group, rows):
    records, raw, previous = originals(group)
    old = [dict(repo=r["repo"], task=r["task"], **r[previous]) for r in records]
    for r, base in zip(rows, records, strict=True):
        if not r["accepted"] and any(r[k] != base[raw][k] for k in METRICS + ("changed_files",)):
            raise ValueError("Unverified change")
        if (
            r["covered"] + r["missing"] + r["wrong_types"] != r["expected"]
            or r["strict"]
            and not (
                r["exact_schema"]
                and r["ran"]
                and r["compiled"]
                and r["changed_files"] == ["models/" + r["task"] + ".sql"]
            )
        ):
            raise ValueError("Invalid outcome")
    return dict(
        scheduled=len(rows),
        attempted=len(rows),
        graded=len(rows),
        additional_requests=0,
        **{k: sum(r[k] for r in rows) for k in METRICS + ("accepted", "held", "inferred", "seconds")},
        changes=paired(old, rows),
        cases=rows,
    )


def run(verify):
    report = {"files": {p.name: digest(p) for p in FILES}}
    if verify:
        source = load(review_width.OUT)
    else:
        jobs = list(review_width.cases())
        if not all((j[-1] / "decision.json").exists() for j in jobs):
            raise ValueError("Complete all selections first")
    for group in GROUPS:
        if verify:
            rows = source[group]["cases"]
        else:
            cases, key, _ = originals(group)
            tasks = [job for job in jobs if job[0] == group]
            rows = [assess(job, c[key]) for job, c in zip(tasks, cases, strict=True)]
        result = summarize(group, rows)
        report[group] = result
        print(
            group,
            {k: v for k, v in result.items() if k not in ("changes", "cases")},
            result["changes"]["fixed"],
            result["changes"]["lost"],
        )
    if verify:
        if source != report:
            raise ValueError("Report drift")
    else:
        save(review_width.OUT, report)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--verify"]):
        raise SystemExit("Use --verify to audit")
    run(bool(sys.argv[1:]))

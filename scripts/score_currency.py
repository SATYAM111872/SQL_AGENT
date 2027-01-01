"""Check all 145 post-study decisions. No grader is imported by currency_study."""

import sys
import tempfile
from pathlib import Path

import currency_study
import score_public
from score_planning import METRICS, grade, validate
from score_grounded import project, paired
from sql_engineering_agent.agent import load, save
from check_freeze import digest

OUT = Path("reports/context/currency.json")
KEYS = METRICS + ("reference_rows", "changed_files")
FILES = [Path("src/sql_engineering_agent/semantics/currency.py"), Path("scripts/currency_study.py")]


def archived():
    width = load(Path("reports/context/width.json"))
    for group in ("dev", "holdout", "context"):
        for c in width[group]["cases"]:
            yield dict(task=c["task"], repo=c["repo"], group=group, **{k: c[k] for k in KEYS})
    for c in load(Path("reports/context/replication.json"))["cases"]:
        yield dict(task=c["task"], repo=c["repo"], group="replication", **c["final"])


def measure(broad):
    jobs = list(currency_study.jobs(broad))
    if not all((j[-1] / "decision.json").exists() for j in jobs):
        raise ValueError("Finish all decisions first")
    rows = []
    for job, previous in zip(jobs, archived(), strict=True):
        group, e, root, source, _, _, _, initial, dest = job
        name = e["name"]
        if (group, e["repo"], name) != (previous["group"], previous["repo"], previous["task"]):
            raise ValueError("Order mismatch")
        decision = load(dest / "decision.json")
        selected = dest / "candidate" if decision["accepted"] else initial
        if load(dest / "selected.json") != load(selected / "prediction.json"):
            raise ValueError("Invalid selection")
        result = previous.copy()
        if decision["accepted"]:
            with tempfile.TemporaryDirectory(dir=root) as tmp, project(root, source.parent):
                ref = score_public.materialize(e, Path(tmp))
                if grade(initial, False, Path(tmp), name, ref) != {k: previous[k] for k in KEYS}:
                    raise ValueError("Previous score drift")
                result.update(grade(selected, False, Path(tmp), name, ref))
        rows.append(
            dict(
                **result,
                accepted=decision["accepted"],
                casts=len(decision["casts"]),
                skipped=len(decision["skipped"]),
                seconds=decision["seconds"],
            )
        )
    return rows


def report(rows):
    old = list(archived())
    for before, after in zip(old, rows, strict=True):
        validate(dict(**after, requests=0, usd=0, tokens=0), after["task"])
        if (
            before["group"] != after["group"]
            or not after["accepted"]
            and any(before[k] != after[k] for k in KEYS)
        ):
            raise ValueError("Unexpected edit")
        if after["accepted"] and (
            not after["casts"]
            or not after["ran"]
            or any(before[k] != after[k] for k in ("missing", "extra", "changed_files"))
        ):
            raise ValueError("Invalid cast")
    summary = {}
    for group in ("dev", "holdout", "context", "replication", "all"):
        original = [r for r in old if group == "all" or r["group"] == group]
        part = [r for r in rows if group == "all" or r["group"] == group]
        totals = {k: sum(c[k] for c in part) for k in METRICS + ("seconds", "accepted", "skipped")}
        summary[group] = dict(
            scheduled=len(part),
            attempted=len(part),
            graded=len(part),
            additional_requests=0,
            **totals,
            changes=paired(original, part),
        )
    return dict(files={p.name: digest(p) for p in FILES}, summary=summary, cases=rows)


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        data = load(OUT)
        for name in ("broad", "staging"):
            if report(data[name]["cases"]) != data[name]:
                raise ValueError("Report drift")
    elif not sys.argv[1:]:
        data = dict(broad=report(measure(True)), staging=report(measure(False)))
        save(OUT, data)
    else:
        raise SystemExit("Use --verify or no arguments")
    for policy in data:
        for g, s in data[policy]["summary"].items():
            print(
                policy,
                g,
                s["strict"],
                s["covered"],
                s["wrong_types"],
                s["accepted"],
                len(s["changes"]["fixed"]),
                len(s["changes"]["lost"]),
            )

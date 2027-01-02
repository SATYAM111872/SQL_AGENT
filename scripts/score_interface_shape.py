"""Grade all projection and type replays against independently materialized outputs."""

from pathlib import Path
import sys
import tempfile

import interface_shape as study
import score_interface
import score_public
from score_grounded import project, paired
from score_planning import grade, validate
from score_context import stats
from check_freeze import digest
from sql_engineering_agent.agent import load, save

OUT = Path("reports/interface/shape.json")


def measure():
    jobs = list(study.jobs())
    decisions = []
    for job in jobs:
        folder = study.trial.location(job, "interface")
        evidence = load(folder / "shape/decisions.json")
        if evidence["policy"] != digest(study.POLICY):
            raise ValueError("Policy changed")
        decisions.append(evidence["actions"])
    rows = []
    for job, actions in zip(jobs, decisions, strict=True):
        e, root, source = job
        name = e["name"]
        folder = study.trial.location(job, "interface")
        row = dict(task=name, repo=e["repo"])
        with tempfile.TemporaryDirectory(dir=root) as tmp, project(root, source.parent):
            ref = score_public.materialize(e, Path(tmp))
            for key in study.POLICIES:
                evidence = actions[key]
                selected = (
                    folder / "shape" / evidence["ident"] if evidence["accepted"] else folder / "initial"
                )
                row[key] = dict(
                    result=grade(selected, False, Path(tmp), name, ref),
                    seconds=evidence["seconds"],
                    reason=evidence["reason"],
                    added=len(evidence["added"]),
                    casts=len(evidence["casts"]),
                )
        rows.append(row)
    return rows


def report(rows):
    original = load(score_interface.OUT)["cases"]
    summary = {}
    for key in study.POLICIES:
        before = []
        after = []
        for old, row in zip(original, rows, strict=True):
            audit = row[key]
            old_grade = old["interface"]
            new = audit["result"]
            validate(dict(**new, requests=0, tokens=0, usd=0, seconds=audit["seconds"]), row["task"])
            if (
                min(audit["added"], audit["casts"]) < 0
                or key == "projection"
                and audit["casts"]
                or key == "types"
                and audit["added"]
                or audit["reason"] != "verified"
                and old_grade != new
            ):
                raise ValueError("Unjustified changes")
            if audit["reason"] == "verified" and (
                not new["ran"] or not (audit["added"] or audit["casts"])
            ):
                raise ValueError("Unverified output")
            before.append(dict(repo=old["repo"], task=old["task"], **old_grade))
            after.append(dict(repo=row["repo"], task=row["task"], **new))
        summary[key] = dict(
            **stats([r[key] for r in rows], "result"),
            rebuilt=sum(r[key]["reason"] == "verified" for r in rows),
            extra_requests=0,
            seconds=sum(r[key]["seconds"] for r in rows),
            changes=paired(before, after),
        )
    return dict(
        policy=digest(study.POLICY),
        replay=digest(Path(study.__file__)),
        baseline=digest(score_interface.OUT),
        summary=summary,
        cases=rows,
    )


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--verify"]):
        raise SystemExit("Expected --verify or no arguments")
    verify = bool(sys.argv[1:])
    result = report(load(OUT)["cases"] if verify else measure())
    if verify and result != load(OUT):
        raise ValueError("Replay drift")
    if not verify:
        save(OUT, result)
    for key, summary in result["summary"].items():
        print(key, {k: v for k, v in summary.items() if k != "changes"}, summary["changes"]["lost"])

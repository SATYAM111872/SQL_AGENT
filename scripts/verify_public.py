"""Recalculate public report totals offline without model access or benchmark downloads."""

from pathlib import Path
from analytics import tasks
from public_models import LOCK
from score_analytics import summary
from sql_engineering_agent.agent import load

ROOT = Path("reports/public_models")


def verify(label, report, names):
    cases = report["cases"]
    if [c["task"] for c in cases] != names or len(names) != len(set(names)):
        raise ValueError("Task inventory changed")
    expected = summary(cases)
    for c in cases:
        if c["strict"] and not (
            c["compiled"]
            and c["ran"]
            and c["covered"] == c["expected"]
            and c["exact_schema"]
            and c["changed_files"] == ["models/" + c["task"] + ".sql"]
        ):
            raise ValueError("Missing completion evidence")
        if label in ("results", "retry"):
            if c["covered"] + c["missing"] + c["wrong_types"] != c["expected"]:
                raise ValueError("Column counts inconsistent")
            if label == "results" and (c["repaired"] or c["strict"] != c["first_strict"]):
                raise ValueError("Unexpected repair")
    if label in ("results", "retry"):
        for k in ("missing", "extra", "wrong_types", "original_reference_strict"):
            expected[k] = sum(c[k] for c in cases)
    else:
        expected["tables"] = sum(c["table"] for c in cases)
        expected["query_changed"] = sum(c["query_changed"] for c in cases)
        expected["task_success"] = sum(c["table"] and c["strict"] and c["repaired"] for c in cases)
    if expected != report["summary"]:
        raise ValueError("Incorrect report summary")
    return expected


if __name__ == "__main__":
    controls = [t[1] for t in tasks()]
    for label, names in [
        ("results", [e["name"] for e in load(LOCK)["cases"]]),
        (
            "retry",
            [c["task"] for c in load(ROOT / "results.json")["cases"] if c["compiled"] and not c["ran"]],
        ),
        ("views", controls),
        ("faults", controls[::3]),
    ]:
        print(label, verify(label, load(ROOT / (label + ".json")), names))

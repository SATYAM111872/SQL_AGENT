"""Independent SQLite oracles, evaluated only after the entire generation cohort closes."""

import hashlib
import shutil
import sqlite3
import tempfile
from collections import Counter
from pathlib import Path

import duckdb

from analytics import ROOT, INPUTS, tasks, freeze, LOCK
from check_freeze import digest
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import records
from sql_engineering_agent.provider import configuration
from sql_engineering_agent.repository import connect, quote

REFERENCE = Path("scripts/analytics_reference.sql")
REPORT = Path("reports/analytics")


def queries():
    parts = REFERENCE.read_text().split("-- @")[1:]
    return dict(section.split("\n", 1) for section in parts)


def reference(project, sql):
    path = Path("data/analytics") / (project + ".db")
    if hashlib.sha256(path.read_bytes()).hexdigest() != INPUTS[project][0]:
        raise ValueError("Dataset changed")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        rows = db.execute(sql).fetchall()
        if not rows:
            raise ValueError("Empty oracle")
        return Counter(rows)
    finally:
        db.close()


def compare(db, name, columns, expected):
    schema = [(f["name"], f["data_type"]) for f in columns]
    result = dict(covered=0, exact_schema=False, strict=False)
    if not db or not db.exists():
        return result
    with tempfile.TemporaryDirectory(dir=db.parent) as folder:
        local = Path(folder) / "inputs.duckdb"
        shutil.copyfile(db, local)
        with connect(local) as con:
            try:
                cursor = con.execute("select * from main." + quote(name))
                actual = [(x[0], str(x[1])) for x in cursor.description]
                result["covered"] = len(set(schema) & set(actual))
                result["exact_schema"] = schema == actual
                result["strict"] = schema == actual and Counter(cursor.fetchall()) == expected
            except duckdb.CatalogException:
                pass
    return result


def measure(folder, project, name, columns, expected):
    state = load(folder / "checkpoint.json")
    trace = list(records(folder / "trace.jsonl"))

    def trial(index, filename):
        row = state["history"][index] if index >= 0 else {}

        def success(command):
            return any(
                step["command"] == command
                and step["code"] == 0
                and step["nodes"].get(f"model.{project}.{name}") == "success"
                for step in row.get("steps", [])
            )

        ran = success("run")
        changed = row.get("changed_files", [])
        db = folder / filename if ran and changed == [f"models/{name}.sql"] else None
        return dict(
            compiled=success("compile"),
            ran=ran,
            changed_files=changed,
            **compare(db, name, columns, expected),
        )

    final = trial(state["best"], "prediction.duckdb")
    first = trial(0, "first.duckdb") if state["history"] else final
    return dict(
        task=name,
        project=project,
        expected=len(columns),
        reference_rows=expected.total(),
        first_strict=first["strict"],
        repaired=len(state["history"]) > 1,
        checks=state["status"] == "passed",
        reason=state["reason"],
        seconds=state["duration"],
        tokens=sum(
            t.get("input", 0) + t.get("output", 0) for t in trace if t["event"] == "model_completed"
        ),
        requests=sum(t["event"] == "model_requested" for t in trace),
        usd=sum(t.get("cost", 0) for t in trace),
        **final,
    )


def summary(cases):
    n = len(cases)
    totals = {
        k: sum(c[k] for c in cases)
        for k in (
            "first_strict",
            "repaired",
            "checks",
            "strict",
            "compiled",
            "ran",
            "exact_schema",
            "covered",
            "expected",
            "tokens",
            "requests",
            "usd",
            "seconds",
            "reference_rows",
        )
    }
    recovered = sum(not c["first_strict"] and c["strict"] for c in cases)
    lost = sum(c["first_strict"] and not c["strict"] for c in cases)
    return dict(
        scheduled=n,
        attempted=n,
        graded=n,
        upstream_credit=None,
        **totals,
        mean_seconds=totals["seconds"] / n,
        mean_usd=totals["usd"] / n,
        recovered=recovered,
        regressed=lost,
        recovery=recovered / (n - totals["first_strict"]) if n > totals["first_strict"] else None,
        regression=lost / totals["first_strict"] if totals["first_strict"] else None,
    )


def ensure_closed(root, entries):
    for _, name, _, _ in entries:
        state = load(root / name / "checkpoint.json")
        if state["status"] not in ("passed", "failed") or not state["history"]:
            raise ValueError("Incomplete cohort")


def score(stress=False):
    if load(LOCK) != freeze(configuration()[0]):
        raise ValueError("Release changed")
    entries = list(tasks())
    root = ROOT / "predictions"
    ensure_closed(root, entries)
    if stress:
        entries = entries[::3]
        root = ROOT / "faults"
        ensure_closed(root, entries)
    sql = queries()
    cases = [
        measure(root / name, project, name, columns, reference(project, sql[name]))
        for project, name, columns, _ in entries
    ]
    REPORT.mkdir(exist_ok=True, parents=True)
    save(
        REPORT / ("faults.json" if stress else "results.json"),
        dict(reference_sha256=digest(REFERENCE), summary=summary(cases), cases=cases),
    )
    print(summary(cases))


if __name__ == "__main__":
    import sys

    score("--faults" in sys.argv)

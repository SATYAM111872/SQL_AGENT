"""Post-inference metrics for a shared-first-generation contract study."""

import argparse
from pathlib import Path

import duckdb
from independent_check import matches

from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import SUITE, gold_paths, records
from sql_engineering_agent.evaluation import run_path, score_controls
from sql_engineering_agent.evidence import candidate_evidence
from sql_engineering_agent.metrics import paired, rows
from sql_engineering_agent.repository import connect, quote


def assess(pred, gold, tables, executed):
    """Count correctly typed names only for successfully materialized targets."""

    def columns(path, name):
        if not path.is_file():
            return {}
        try:
            with connect(path) as con:
                return {
                    x[0]: str(x[1])
                    for x in con.execute("select * from main." + quote(name) + " limit 0").description
                }
        except duckdb.CatalogException:
            return {}

    expected = covered = 0
    exact = True
    for name in tables:
        right = columns(gold, name)
        if not right:
            raise ValueError("Missing reference relation")
        left = columns(pred, name) if name in executed else {}
        covered += len(right.items() & left.items())
        expected += len(right)
        exact &= right == left
    return dict(
        expected=expected,
        covered=covered,
        exact_schema=exact,
        full_match=matches(pred, gold, tables) if exact else False,
    )


def measure(run, version):
    root = run_path(run)
    meta = load(root / "run.json")
    if not meta["ended"] or meta["split"] != "dev":
        raise ValueError("Complete dev runs only")
    score_controls(run)
    targets = {
        x["instance_id"]: x["evaluation"]["parameters"]["condition_tabs"]
        for x in records(SUITE / "gold/spider2_eval.jsonl")
    }
    cases = []
    first = version in ("v7", "v8")
    for row in rows(run):
        task = row["task"]
        case = dict(task=task, status=row["status"])
        cases.append(case)
        if row["status"] == "unavailable":
            continue
        folder = root / task
        state = load(folder / "checkpoint.json")
        trial = state["history"][0 if first else state["best"]] if state["history"] else {}
        if first and (folder / "first.duckdb").exists() and not (folder / "first_score.json").is_file():
            raise ValueError("Missing first candidate grade")
        score = (
            load(folder / "first_score.json")["score"]
            if first and (folder / "first_score.json").exists()
            else row["score"]
        )
        checks = row["checks"]
        if first:
            checks = trial.get("stage") == 5 or (version == "v7" and trial.get("error") == "contract")
        ev = candidate_evidence(folder, task, trial, score, checks, first=first)
        trace = records(folder / "trace.jsonl")
        if first:
            trace = trace[
                : next((i for i, t in enumerate(trace) if t["event"] == "repair_started"), len(trace))
            ]
            case["status"] = "passed" if checks else "failed"
        duration = trial.get("elapsed_seconds", row["seconds"]) if first else row["seconds"]
        if version == "v7":
            duration -= sum(t["duration"] for t in trace if t["event"] == "contract_checked")
        db = folder / ("first.duckdb" if first else "prediction.duckdb")
        executed = {Path(p).stem for p in ev["executed_changes"]}
        comparison = assess(db, gold_paths()[task], targets[task], executed)
        case.update(
            **comparison,
            **ev,
            score=score,
            checks=checks,
            seconds=duration,
            strict=bool(ev["confirmed_completion"] and comparison["full_match"]),
            tokens=sum(
                t.get("input", 0) + t.get("output", 0) for t in trace if t["event"] == "model_completed"
            ),
            calls=sum(t["event"] == "model_requested" for t in trace),
            usd=sum(t.get("cost", 0) for t in trace),
            issues=len(trial.get("issues", [])),
            reason="checks_passed" if checks else trial.get("error", row["reason"]),
        )
    taken = [c for c in cases if c["status"] != "unavailable"]
    totals = {
        key: sum(c[key] for c in taken if c[key] is not None)
        for key in (
            "score",
            "checks",
            "strict",
            "expected",
            "covered",
            "exact_schema",
            "full_match",
            "dbt_compile",
            "calls",
            "tokens",
            "usd",
            "seconds",
        )
    }
    totals.update(
        scheduled=len(cases),
        attempted=len(taken),
        graded=sum(c["score"] is not None for c in taken),
        compile_attempts=sum(c["dbt_compile"] is not None for c in taken),
    )
    print(version, totals, flush=True)
    return dict(version=version, run=run, totals=totals, cases=cases)


def study(ids, dest):
    metas = [load(run_path(i) / "run.json") for i in ids]
    if [m["variant"] for m in metas] not in (["v1", "v6", "v9"], ["v5", "v6", "v9"]) or not all(
        m["ids"] == metas[0]["ids"] and m["config"] == metas[0]["config"] for m in metas
    ):
        raise ValueError("Unmatched runs")
    from compare_repair import compare

    compare(ids[2], dest / "repair")
    runs = [measure(r, f"v{i}") for i, r in enumerate([*ids, ids[2], ids[2]], 5)]
    summary = []
    for run in runs:
        summary.append(
            [
                dict(
                    task=c["task"],
                    status=c["status"],
                    **{k: c.get(k) for k in ("strict", "score", "checks", "exact_schema")},
                )
                for c in run["cases"]
            ]
        )
    effects = {
        k: paired(summary[3], summary[4], k) for k in ("strict", "score", "checks", "exact_schema")
    }
    choice = min(runs, key=lambda r: (-r["totals"]["strict"], r["totals"]["calls"], r["version"]))[
        "version"
    ]
    save(dest / "study.json", dict(runs=runs, repair_effect=effects, selected=choice))
    print("Decision", choice, effects)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("runs", nargs=3)
    cli.add_argument("--out", type=Path, default=Path("reports/contracts"))
    args = cli.parse_args()
    study(args.runs, args.out)

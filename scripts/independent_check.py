"""Post-inference only. Compare named rows jointly, with duplicates, on every expected column."""

import argparse
from pathlib import Path
import duckdb
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import SUITE, records, gold_paths, EXAMPLES
from sql_engineering_agent.evaluation import run_path, score_controls
from sql_engineering_agent.metrics import rows, paired, report
from sql_engineering_agent.repository import quote


def matches(actual, expected, tables, allow_extra=False):
    if not actual.is_file() or not expected.is_file() or not tables:
        return None
    try:
        with duckdb.connect(
            config={"threads": 2, "memory_limit": "2GB", "autoload_known_extensions": False}
        ) as con:
            for alias, path in (("candidate", actual), ("reference", expected)):
                escaped = str(path.resolve()).replace("'", "''")
                con.execute(f"attach '{escaped}' as {alias} (read_only)")
            con.execute("set enable_external_access=false")
            available = {
                row[0]
                for row in con.execute(
                    "select table_name from information_schema.tables where table_catalog='candidate' and table_schema='main'"
                ).fetchall()
            }
            for name in tables:
                if name not in available:
                    return False
                a, b = [f"{alias}.main.{quote(name)}" for alias in ("candidate", "reference")]

                def columns(table):
                    return {
                        r[0]: str(r[1])
                        for r in con.execute(f"select * from {table} limit 0").description
                    }

                left, right = columns(a), columns(b)
                if left != right and not (allow_extra and right.items() <= left.items()):
                    return False
                fields = ", ".join(map(quote, right))
                x, y = [f"select {fields} from {table}" for table in (a, b)]
                if con.execute(
                    f"select exists((({x}) except all ({y})) union all (({y}) except all ({x})))"
                ).fetchone()[0]:
                    return False
            return True
    except duckdb.Error:
        return None


def audit(run):
    root = run_path(run)
    meta = load(root / "run.json")
    if not meta["ended"]:
        raise ValueError("Finish inference before auditing")
    score_controls(run)
    tables = {
        r["instance_id"]: r["evaluation"]["parameters"]["condition_tabs"]
        for r in records(SUITE / "gold/spider2_eval.jsonl")
    }
    cases = []
    for r in rows(run):
        task = r["task"]
        case = {
            k: r[k]
            for k in (
                "task",
                "status",
                "score",
                "original_score",
                "changed_files",
                "executed_changes",
                "execution",
                "tests",
                "checks",
                "confirmed_completion",
                "repairs",
            )
        }
        case["full_match"] = None
        case["starting_match"] = None
        if r["score"] == 1:
            gold = gold_paths()[task]
            case["full_match"] = matches(root / task / "prediction.duckdb", gold, tables[task])
            case["starting_match"] = matches(
                EXAMPLES / task / (task[:-3] + ".duckdb"), gold, tables[task]
            )
        case["independent"] = (
            None
            if r["score"] is None
            or (r["score"] == 1 and (case["full_match"] is None or case["starting_match"] is None))
            else bool(
                r["confirmed_completion"]
                and case["full_match"] is True
                and case["starting_match"] is False
            )
        )
        # Also record exact expected values when the only permitted difference is extra columns.
        if r["score"] == 1:
            case["expected_projection"] = matches(
                root / task / "prediction.duckdb", gold, tables[task], allow_extra=True
            )
        if r["score"] == 1:
            pred = root / task / "prediction.duckdb"
            save(
                root / task / "independent.json",
                dict(
                    full_match=case["full_match"],
                    starting_match=case["starting_match"],
                    prediction_mtime=pred.stat().st_mtime_ns,
                ),
            )
        cases.append(case)
    counts = dict(
        scheduled=len(cases),
        attempted=sum(c["status"] not in ("pending", "unavailable") for c in cases),
        graded=sum(c["score"] is not None for c in cases),
        credited=sum(c["score"] == 1 for c in cases),
        attributed=sum(c["confirmed_completion"] is True for c in cases),
        independently_confirmed=sum(c["independent"] is True for c in cases),
    )
    print(run, counts, flush=True)
    return dict(run=run, variant=meta["variant"], counts=counts, cases=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", nargs="+")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    data = [audit(run) for run in args.runs]
    result = {"runs": data}
    if len(data) == 2:
        a, b = data
        if [c["task"] for c in a["cases"]] != [c["task"] for c in b["cases"]]:
            raise ValueError("Unmatched cohorts")
        result["pairs"] = {
            k: paired(a["cases"], b["cases"], k)
            for k in ("score", "checks", "confirmed_completion", "independent")
        }
    for item in data:
        folder = run_path(item["run"])
        first = []
        for case in item["cases"]:
            base = folder / case["task"]
            score = base / "first_score.json"
            if not score.exists():
                continue
            from sql_engineering_agent.evidence import candidate_evidence

            row = load(base / "checkpoint.json")["history"][0]
            grade = load(score)["score"]
            ev = candidate_evidence(base, case["task"], row, grade, row["stage"] == 5, first=True)
            confirmed = False
            if ev["confirmed_completion"]:
                task = case["task"]
                names = next(
                    r["evaluation"]["parameters"]["condition_tabs"]
                    for r in records(SUITE / "gold/spider2_eval.jsonl")
                    if r["instance_id"] == task
                )
                expected = gold_paths()[task]
                confirmed = (
                    matches(base / "first.duckdb", expected, names) is True
                    and matches(EXAMPLES / task / (task[:-3] + ".duckdb"), expected, names) is False
                )
            first.append(
                dict(
                    task=case["task"],
                    status="observed",
                    independent=confirmed,
                    score=grade,
                    checks=row["stage"] == 5,
                    **ev,
                )
            )
        if first:
            item["first"] = first
            item["repair_effect"] = {
                k: paired(first, item["cases"], k)
                for k in ("independent", "score", "checks", "confirmed_completion")
            }
    report(args.runs, args.out)
    save(args.out / "independent.json", result)

"""Offline comparison for cached SQL repairs. Never imported by generation."""

from collections import Counter
from pathlib import Path
import duckdb
from repair_probe import CONFIG, PROBE
from analytics import ROOT, tasks
from score_analytics import ensure_closed, measure, queries, reference, summary
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.execution import validate_sql
from sql_engineering_agent.repository import connect


def initial_match(db, sql, columns, expected):
    match = CONFIG.match(sql)
    query = sql[match.end() :]
    validate_sql(query)
    with connect(db) as c:
        try:
            cursor = c.execute(query)
            schema = [(f["name"], f["data_type"]) for f in columns]
            return (
                schema == [(f[0], str(f[1])) for f in cursor.description]
                and Counter(cursor.fetchall()) == expected
            )
        except duckdb.BinderException:
            return False


def score(group, entries):
    ensure_closed(PROBE / group, entries)
    cases = []
    for project, name, columns, _ in entries:
        folder = PROBE / group / name
        expected = reference(project, queries()[name])
        case = measure(folder, project, name, columns, expected)
        path = f"models/{name}.sql"
        start = load(folder / "initial.json")[path]
        pred = folder / "prediction.json"
        final = load(pred).get(path, "") if pred.exists() else ""
        case["first_strict"] = initial_match(ROOT / project / "inputs.duckdb", start, columns, expected)
        case["repaired"] = bool(final and start.strip() != final.strip())
        case["query_changed"] = CONFIG.sub("", start).strip() != CONFIG.sub("", final).strip()
        case["table"] = False
        if case["ran"]:
            with connect(folder / "prediction.duckdb") as c:
                case["table"] = bool(
                    c.execute(
                        "select 1 from information_schema.tables where table_schema='main' and table_name=? and table_type='BASE TABLE'",
                        [name],
                    ).fetchone()
                )
        cases.append(case)
    result = summary(cases)
    result["tables"] = sum(c["table"] for c in cases)
    result["query_changed"] = sum(c["query_changed"] for c in cases)
    result["task_success"] = sum(c["table"] and c["strict"] and c["repaired"] for c in cases)
    return dict(summary=result, cases=cases)


if __name__ == "__main__":
    out = Path("reports/public_models")
    out.mkdir(exist_ok=True, parents=True)
    for group, entries in [("faults", list(tasks())[::3]), ("views", list(tasks()))]:
        report = score(group, entries)
        save(out / (group + ".json"), report)
        print(group, report["summary"], flush=True)

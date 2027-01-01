"""One repair after a read-only contract check. No reference data or grading in this process."""

import re
from pathlib import Path
import duckdb
from analytics import ROOT, tasks, freeze, LOCK
from sql_engineering_agent.agent import load, solve, save
from sql_engineering_agent.execution import validate_sql
from sql_engineering_agent.provider import Gemini, Ledger, configuration
from sql_engineering_agent.repository import connect

PROBE = ROOT / "probe"
CONFIG = re.compile(
    r"""^\s*{{\s*config\s*\(\s*materialized\s*=\s*['"](table|view)['"]\s*\)\s*}}""", re.I
)


def preflight(sql, db, columns):
    config = CONFIG.match(sql)
    if not config:
        raise ValueError("Expected literal table or view materialization")
    query = sql[config.end() :].strip()
    validate_sql(query)
    if "{" in query:
        raise ValueError("Only physical input tables supported")
    issues = []
    if config[1].lower() != "table":
        issues.append("Model materialized as view. Change to table and preserve all SQL semantics.")
    with connect(db) as con:
        try:
            actual = [tuple(r[:2]) for r in con.execute("describe " + query).fetchall()]
        except duckdb.BinderException as exc:
            issues.append(str(exc)[:700])
        else:
            expected = [(f["name"], f["data_type"]) for f in columns]
            if actual != expected:
                issues.append(f"Expected {expected}, found {actual}")
    return issues


class Repair:
    def __init__(self, client, db, columns, candidate):
        self.client = client
        self.cfg = client.cfg
        self.db = db
        self.columns = columns
        self.candidate = candidate

    def ask(self, task, prompt, kind, schema, trace, deadline):
        if kind != "generate" or len(self.candidate) != 1:
            raise ValueError("Expected one model and one repair")
        issues = preflight(next(iter(self.candidate.values())), self.db, self.columns)
        if not issues:
            raise ValueError("No fault detected")
        trace("repair_started", trigger="preflight")
        prompt["feedback"] = dict(error="contract", detail=str(issues), current_changes=self.candidate)
        return self.client.ask(task, prompt, "repair", schema, trace, deadline)


def run():
    cfg, key = configuration()
    if load(LOCK) != freeze(cfg):
        raise ValueError("Analytics release changed")
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for group, entries in [("faults", list(tasks())[::3]), ("views", list(tasks()))]:
        for project, name, columns, _ in entries:
            dest = PROBE / group / name
            state = dest / "checkpoint.json"
            if state.exists() and load(state)["status"] in ("passed", "failed"):
                continue
            src = ROOT / "predictions" / name
            candidate = load((src if group == "views" else ROOT / "faults" / name) / "candidate-0.json")
            if group == "views":
                candidate = {
                    k: CONFIG.sub("{{ config(materialized='view') }}", v, count=1)
                    for k, v in candidate.items()
                }
            dest.mkdir(parents=True, exist_ok=True)
            save(dest / "initial.json", candidate)
            db = ROOT / project / "inputs.duckdb"
            objective = load(src / "contract.json")["request"]
            result = solve(
                "probe-" + group,
                name,
                objective,
                ROOT / "tasks" / name,
                db,
                dest,
                "v8",
                Repair(client, db, columns, candidate),
            )
            print(group, name, result["status"], round(result["duration"], 2), flush=True)
            if result["status"] == "paused":
                return


if __name__ == "__main__":
    run()

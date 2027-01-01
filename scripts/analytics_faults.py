"""Replay every third first proposal with a controlled output defect, then use normal V9."""

import re
from pathlib import Path

from analytics import LOCK, ROOT, freeze, tasks
from sql_engineering_agent.agent import load, solve
from sql_engineering_agent.execution import Proposal, Edit
from sql_engineering_agent.provider import Gemini, Ledger, configuration


def damage(sql, column, mode):
    # Keep any dbt config outside the wrapper. Defects change one projection only.
    body = sql.strip().removesuffix(";")
    config = re.match(r"(?is)^\{\{\s*config\s*\(.*?\)\s*\}\}", body)
    prefix = config.group() if config else ""
    projection = [
        f"* exclude ({column})",
        f"* replace (cast({column} as double) as {column})",
        f"* rename ({column} as legacy_metric)",
        f"* replace (obsolete_metric as {column})",
    ][mode]
    return f"{prefix} SELECT {projection} FROM ({body[len(prefix) :]}) AS metrics"


class Replay:
    def __init__(self, client, proposal):
        self.cfg = client.cfg
        self.client = client
        self.proposal = proposal

    def ask(self, task, prompt, kind, schema, trace, deadline):
        if kind == "generate":
            trace("replayed_fault")
            return self.proposal.model_dump_json()
        if kind != "repair":
            raise ValueError("Unexpected request")
        return self.client.ask(task, prompt, kind, schema, trace, deadline)


def run():
    cfg, key = configuration()
    if load(LOCK) != freeze(cfg):
        raise ValueError("Release changed")
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    entries = list(tasks())
    for _, name, _, _ in entries:
        if load(ROOT / "predictions" / name / "checkpoint.json")["status"] not in ("passed", "failed"):
            raise ValueError("Finish primary evaluation first")
    for i, (project, name, columns, _) in enumerate(entries[::3]):
        dest = ROOT / "faults" / name
        state = dest / "checkpoint.json"
        if state.exists() and load(state)["status"] in ("passed", "failed"):
            continue
        path = f"models/{name}.sql"
        sql = load(ROOT / "predictions" / name / "candidate-0.json")[path]
        broken = damage(sql, columns[-1]["name"], i % 4)
        proposal = Proposal(plan="Build the requested metrics", files=[Edit(path=path, sql=broken)])
        objective = load(ROOT / "predictions" / name / "contract.json")["request"]
        result = solve(
            "analytics-faults",
            name,
            objective,
            ROOT / "tasks" / name,
            ROOT / project / "inputs.duckdb",
            dest,
            "v9",
            Replay(client, proposal),
        )
        print(name, result["status"], flush=True)
        if result["status"] == "paused":
            break


if __name__ == "__main__":
    run()

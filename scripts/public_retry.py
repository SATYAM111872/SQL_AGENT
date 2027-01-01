"""Development only. Replay all failed dbt runs after the public first pass."""

from pathlib import Path
from analytics_faults import Replay
from public_models import ROOT, LOCK, policy
from score_analytics import ensure_closed
from sql_engineering_agent.agent import load, solve
from sql_engineering_agent.execution import Proposal, Edit
from sql_engineering_agent.provider import Gemini, Ledger, configuration


def failed_runs(entries):
    ensure_closed(ROOT / "predictions", [(None, e["name"], None, None) for e in entries])
    for e in entries:
        state = load(ROOT / "predictions" / e["name"] / "checkpoint.json")
        if any(s["command"] == "run" and s["code"] for s in state["history"][0]["steps"]):
            yield e


def run():
    lock = load(LOCK)
    cfg, key = configuration()
    if lock["policy"] != policy(cfg):
        raise ValueError("Release mismatch")
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for e in failed_runs(lock["cases"]):
        name = e["name"]
        task = ROOT / "tasks" / name
        folder = ROOT / "retry" / name
        state = folder / "checkpoint.json"
        if state.exists() and load(state)["status"] in ("passed", "failed"):
            continue
        original = load(ROOT / "predictions" / name / "candidate-0.json")
        proposal = Proposal(
            plan="Replay the original SQL", files=[Edit(path=p, sql=s) for p, s in original.items()]
        )
        objective = load(task / "objective.json")
        # This rule uses only execution feedback. No reference-derived date pattern is supplied.
        objective += (
            " On conversion errors, handle mixed text formats explicitly and preserve valid values."
        )
        result = solve(
            "public-retry",
            name,
            objective,
            task / "project",
            task / "inputs.duckdb",
            folder,
            "v9",
            Replay(client, proposal),
        )
        print(name, result["status"], flush=True)
        if result["status"] == "paused":
            return


if __name__ == "__main__":
    run()

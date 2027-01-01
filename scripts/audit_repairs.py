"""Rebuild first predictions for repaired development tasks and score after execution."""

import tempfile
from pathlib import Path

from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import EXAMPLES
from sql_engineering_agent.evaluation import run_path, score_one
from sql_engineering_agent.execution import Proposal, dbt, patch
from sql_engineering_agent.repository import inspect_repo, workspace


def main():
    frozen = load(Path("configs/frozen.json"))
    audit = []
    for run in frozen["selection_runs"]:
        root = run_path(run)
        meta = load(root / "run.json")
        if meta["split"] != "dev":
            raise ValueError("Audit is restricted to the development split")
        for task in meta["ids"]:
            folder = root / task
            history = load(folder / "checkpoint.json")["history"]
            if len(history) < 2 or not (folder / "candidate-0.json").exists():
                continue
            changes = load(folder / "candidate-0.json")
            source = EXAMPLES / task
            with tempfile.TemporaryDirectory(dir="runs") as tmp:
                work = Path(tmp) / "work"
                db = workspace(source, work, source / (task[:-3] + ".duckdb"))
                proposal = Proposal(
                    plan="Replay", files=[{"path": k, "sql": v} for k, v in changes.items()]
                )
                patch(work, proposal, inspect_repo(work))
                steps = dbt(work, ["compile", "run", "test"], [Path(k).stem for k in changes], 120)
                first = score_one(Path(tmp), task, db)
                final = load(folder / "score.json")["score"]
                audit.append(
                    dict(
                        run=run,
                        task=task,
                        variant=meta["variant"],
                        trigger=history[0]["error"],
                        first=first,
                        final=final,
                        commands=[s["code"] for s in steps],
                    )
                )
                print(task, meta["variant"], first, final, flush=True)
    save(Path("reports/repair_audit.json"), audit)


if __name__ == "__main__":
    main()

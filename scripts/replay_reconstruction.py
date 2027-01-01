"""Development rerun using previously released input tasks, with separate scoring."""

import argparse
from dataclasses import asdict
from pathlib import Path

from sql_engineering_agent.agent import load, now, save, solve
from sql_engineering_agent.dataset import records
from sql_engineering_agent.provider import Gemini, Ledger, configuration

BASE = Path("runs/fresh_study")
OUT = Path("reports/lineage")
POLICY = "v6"


def infer(folder):
    cfg, key = configuration()
    if asdict(cfg) != load(Path("configs/contract_release.json"))["config"]:
        raise ValueError("Use the baseline model and budgets")
    tasks = load(BASE / "manifest.json")
    meta = dict(
        variant=POLICY, config=asdict(cfg), tasks=tasks, revision="contract-lineage", split="development"
    )
    folder.mkdir(parents=True, exist_ok=True)
    record = folder / "experiment.json"
    if record.exists() and load(record) != meta:
        raise ValueError("Incompatible replay")
    save(record, meta)
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for item in tasks:
        name = item["name"]
        dest = folder / name
        ckpt = dest / "checkpoint.json"
        if ckpt.exists() and load(ckpt)["status"] in ("passed", "failed", "crash"):
            continue
        objective = f"Implement the missing dbt model {name} at {item['path']}. Reconstruct the complete transformation from project documentation, tests, available upstream models and raw inputs. Follow the project's naming, grain and metric conventions. Change only the requested file."
        result = solve(
            folder.name,
            name,
            objective,
            BASE / "tasks" / name,
            BASE / "inputs.duckdb",
            dest,
            POLICY,
            client,
        )
        print(name, result["status"], result["reason"], flush=True)
        if result["status"] == "paused":
            return
    save(folder / "finished.json", dict(ended=now()))


def score(folder):
    from fresh_tasks import assess_fresh

    if not (folder / "finished.json").is_file():
        raise ValueError("Finish all predictions first")
    items = load(folder / "experiment.json")["tasks"]
    baseline = load(Path("reports/contracts/fresh.json"))
    if [x["name"] for x in items] != [c["task"] for c in baseline["cases"]]:
        raise ValueError("Cohort drift")
    cases = []
    for item in items:
        name = item["name"]
        dest = folder / name
        st = load(dest / "checkpoint.json")
        best = st["history"][st["best"]] if st["best"] >= 0 else {}
        steps = best.get("steps", [])
        executed = any(
            s["command"] == "run" and s["nodes"].get(f"model.{best['project']}.{name}") == "success"
            for s in steps
        )
        check = assess_fresh(
            dest / "prediction.duckdb", BASE / "reference/inputs.duckdb", name, executed
        )
        trace = records(dest / "trace.jsonl")
        checks = st["status"] == "passed"
        changed = best.get("changed_files", [])
        cases.append(
            dict(
                task=name,
                status=st["status"],
                reason=st["reason"],
                changed_files=changed,
                ran=executed,
                checks=checks,
                strict=bool(checks and changed == [item["path"]] and check["full_match"]),
                compiled=any(s["command"] == "compile" and not s["code"] for s in steps),
                compile_attempted=any(s["command"] == "compile" for s in steps),
                seconds=st["duration"],
                calls=sum(e["event"] == "model_requested" for e in trace),
                tokens=sum(
                    e.get("input", 0) + e.get("output", 0)
                    for e in trace
                    if e["event"] == "model_completed"
                ),
                usd=sum(e.get("cost", 0) for e in trace),
                **check,
            )
        )
    totals = {
        k: sum(c[k] for c in cases)
        for k in (
            "strict",
            "exact_schema",
            "ran",
            "checks",
            "compiled",
            "compile_attempted",
            "covered",
            "expected",
            "calls",
            "tokens",
            "seconds",
            "usd",
        )
    }
    totals.update(scheduled=len(items), attempted=len(cases), graded=len(cases), upstream_credit=None)
    changed = {
        k: [
            a["task"]
            for a, b in zip(baseline["cases"], cases, strict=True)
            if a["strict"] != b["strict"] and b["strict"] == v
        ]
        for k, v in (("fixed", True), ("broken", False))
    }
    OUT.mkdir(exist_ok=True, parents=True)
    save(
        OUT / "reconstruction.json",
        dict(run=folder.name, split="development", totals=totals, cases=cases, **changed),
    )
    print(totals, changed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["infer", "score"])
    parser.add_argument("--name", default="lineage_replay")
    args = parser.parse_args()
    if not args.name.isidentifier() or not args.name.startswith("lineage_"):
        raise ValueError("Expected lineage_ prefix")
    (infer if args.stage == "infer" else score)(Path("runs") / args.name)

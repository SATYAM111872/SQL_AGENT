"""Score first and selected candidates using the same generated first patch."""

import argparse
import filecmp
from pathlib import Path

from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import records
from sql_engineering_agent.evaluation import run_path, score_controls, score_one
from sql_engineering_agent.evidence import candidate_evidence
from sql_engineering_agent.metrics import paired, report, rows


def compare(run, out):
    base = run_path(run)
    meta = load(base / "run.json")
    if meta["split"] != "dev" or meta["variant"] not in ("v2", "v9"):
        raise ValueError("Requires a V2 or V9 development run with first candidate snapshots.")
    for task in meta["ids"]:
        folder = base / task
        first = folder / "first.duckdb"
        if not first.is_file():
            continue
        result = folder / "first_score.json"
        if not result.is_file():
            same = filecmp.cmp(first, folder / "prediction.duckdb", shallow=False)
            score = (
                load(folder / "score.json")["score"]
                if same
                else score_one(folder / "first", task, first, timeout=900)
            )
            save(result, dict(score=score, reused_identical=same))
    score_controls(run)
    data = rows(run)
    cases = []
    for r in data:
        folder = base / r["task"]
        if not (folder / "first_score.json").is_file():
            continue
        first = load(folder / "first_score.json")["score"]
        row = load(folder / "checkpoint.json")["history"][0]
        trace = records(folder / "trace.jsonl")
        boundary = next(
            (n for n, event in enumerate(trace) if event["event"] == "repair_started"), len(trace)
        )
        start = trace[:boundary]
        evidence = candidate_evidence(folder, r["task"], row, first, r["first_pass"], first=True)
        initial = dict(
            **evidence,
            score=first,
            checks=r["first_pass"],
            seconds=row["elapsed_seconds"],
            calls=sum(event["event"] == "model_requested" for event in start),
            usd=sum(event.get("cost", 0) for event in start),
        )
        final = {key: r[key] for key in initial}
        cases.append(dict(task=r["task"], before=initial, after=final, repairs=r["repairs"]))
    if not cases:
        raise ValueError("No paired snapshots")

    def side(key):
        return [dict(task=c["task"], status="observed", **c[key]) for c in cases]

    before, after = side("before"), side("after")
    pairs = {
        k: paired(before, after, k) for k in ("score", "checks", "execution", "confirmed_completion")
    }
    totals = {
        k: {
            field: sum(r[field] for r in side(k) if r[field] is not None)
            for field in ("score", "checks", "confirmed_completion", "calls", "usd", "seconds")
        }
        for k in ("before", "after")
    }
    report([run], out)
    save(out / "repair_pairs.json", dict(run=run, cases=cases, paired=pairs, totals=totals))
    print(totals, pairs, flush=True)
    return cases


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    compare(args.run_id, args.out)

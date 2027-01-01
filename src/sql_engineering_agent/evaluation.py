"""Orchestration outside the agent. Never feed scores back to solve()."""

import json
import re
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import asdict
from pathlib import Path

import duckdb

from .agent import load, now, save, solve
from .dataset import EXAMPLES, REV, SEED, SUITE, records, splits, tasks, verify_script
from .execution import environment
from .provider import Config, Gemini, Ledger, configuration
from .repository import inside

RUNS = Path("runs")
FIXTURE = Path("tests/fixtures/shop")
DEMO = "One row per customer with total sales amount as revenue in the totals model."


class Mock:
    cfg = Config()

    def ask(self, task, prompt, kind, schema, trace, deadline):
        if kind == "plan":
            return json.dumps(
                dict(
                    objective=DEMO,
                    models=["totals"],
                    sources=["orders"],
                    grain="customer",
                    joins=[],
                    filters=[],
                    transformations=["sum"],
                    aggregation="sum",
                    dependencies=["orders"],
                    checks=["unique"],
                )
            )
        trace("mock_completed", kind=kind)
        column = "amount" if kind == "repair" else "bad_amount"
        return json.dumps(
            dict(
                plan="Sum by customer and check uniqueness",
                files=[
                    dict(
                        path="models/totals.sql",
                        sql="select customer_id, sum("
                        + column
                        + ") as revenue from {{ ref('orders') }} group by 1",
                    )
                ],
            )
        )


def run_path(run):
    if not re.fullmatch(r"[a-f0-9]{12}", run):
        raise ValueError("Invalid run id")
    return inside(RUNS, RUNS / run)


def metadata(i, file):
    return dict(instance_id=i, answer_type="file", answer_or_path=file.name)


def score_one(folder, i, prediction, suite=SUITE, timeout=300):
    if not re.fullmatch(r"\w+", i) or prediction.suffix != ".duckdb":
        raise ValueError("Invalid submission")
    if suite == SUITE:
        verify_script(suite / "evaluate.py")
        verify_script(suite / "eval_utils.py")
    sub = inside(folder, folder / "submission")
    target = inside(folder, sub / i / prediction.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(prediction, target)
    (sub / "results_metadata.jsonl").write_text(json.dumps(metadata(i, target)) + "\n", encoding="utf8")
    gold = suite / "gold"
    entry = next(r for r in records(gold / "spider2_eval.jsonl") if r["instance_id"] == i)
    expected = inside(gold, gold / i / entry["evaluation"]["parameters"]["gold"])
    if not expected.is_file():
        raise FileNotFoundError("Missing scoring assets")
    with duckdb.connect(str(expected), read_only=True, config={"enable_external_access": False}) as conn:
        conn.execute("show tables")
    result = subprocess.run(
        [sys.executable, "evaluate.py", "--result_dir", str(sub.resolve()), "--gold_dir", "gold"],
        cwd=suite,
        capture_output=True,
        timeout=timeout,
        env=environment(),
        encoding="utf8",
        stdin=subprocess.DEVNULL,
    )
    # The official evaluator prints gold parameters on success. Discard everything but the summary.
    match = re.search(r"(?m)^[01]\.0 ([01]) 1\s*\Z", result.stdout)
    if result.returncode or not match:
        raise RuntimeError("Evaluator failed")
    return int(match[1])


def evaluate(
    split="dev",
    variant=None,
    limit=None,
    ids=None,
    resume=None,
    failed=False,
    demo=False,
    run_id=None,
    defer_scoring=False,
):
    if variant is None:
        variant = "v2" if demo else "v1"
    if failed:
        if not resume:
            raise ValueError("Supply a previous benchmark run")
        prior = run_path(resume)
        parent = load(prior / "run.json")
        if parent["demo"] or parent["split"] == "local":
            raise ValueError("Only benchmark runs support failed-task reruns")
        retry = []
        for task in parent["ids"]:
            folder = inside(prior, prior / task)
            checkpoint = folder / "checkpoint.json"
            score = folder / "score.json"
            if (checkpoint.exists() and load(checkpoint)["status"] in ("failed", "crash")) or (
                score.exists() and load(score).get("score") == 0
            ):
                retry.append(task)
        if not retry:
            print("No failed tasks")
            return resume
        return evaluate("rerun-" + resume, parent["variant"], ids=retry, defer_scoring=defer_scoring)
    run = resume or run_id or uuid.uuid4().hex[:12]
    base = run_path(run)
    base.mkdir(parents=True, exist_ok=bool(resume))
    print("run", run, flush=True)
    if resume:
        meta = load(base / "run.json")
        demo, variant, ids = meta["demo"], meta["variant"], meta["ids"]
        if (
            meta["split"] == "local"
            or not demo
            and (meta["revision"] != REV or not set(ids) <= tasks().keys())
        ):
            raise ValueError("Cannot resume this dataset")
        meta["ended"] = None
    else:
        ids = ["fixture"] if demo else (ids or splits(tasks())[split][:limit])
        if not demo and (not set(ids) <= tasks().keys() or len(ids) != len(set(ids))):
            raise ValueError("Unknown or duplicate task")
    cfg, key = (Config(), "") if demo else configuration()
    if (
        resume
        and not demo
        and Path("data/assets.json").exists()
        and load(Path("data/assets.json")) != meta["assets"]
    ):
        raise ValueError("Database source changed. Start a separate run.")
    if resume and asdict(cfg) != meta["config"]:
        raise ValueError("Configuration changed. Start a new run.")
    client = Mock() if demo else Gemini(cfg, key, Ledger(RUNS / "budget.sqlite", cfg))
    if not resume:
        meta = dict(
            run_id=run,
            variant=variant,
            split="fixture" if demo else split,
            ids=ids,
            config=asdict(cfg),
            revision=None if demo else REV,
            pipeline_revision="contract-lineage-bounded"
            if variant in ("v6", "v7", "v8", "v9")
            else "dependency-index-v3.1",
            seed=SEED,
            started=now(),
            demo=demo,
            ended=None,
            model="scripted" if demo else cfg.model,
            assets="fixture"
            if demo
            else load(Path("data/assets.json"))
            if Path("data/assets.json").exists()
            else "unverified",
        )
        save(base / "run.json", meta)
    for i in ids:
        folder = inside(base, base / i)
        prev = folder / "checkpoint.json"
        if prev.exists():
            old = load(prev)
            if old["status"] in ("passed", "failed", "crash"):
                continue
        folder.mkdir(exist_ok=True)
        if demo:
            source, objective, db = FIXTURE, DEMO, folder / "shop.duckdb"
            with duckdb.connect(str(db)) as c:
                c.execute("create or replace table sales(customer_id int,amount int)")
                c.execute("insert into sales values (1,10),(1,12),(2,3)")
        else:
            source, objective = EXAMPLES / i, tasks()[i]
            db = source / (i[:-3] + ".duckdb")
            if not db.is_file():
                save(
                    prev,
                    dict(
                        status="unavailable",
                        reason="missing_database",
                        task_id=i,
                        history=[],
                        duration=0,
                    ),
                )
                print(i, "missing_database", flush=True)
                continue
        result = solve(run, i, objective, source, db, folder, variant, client)
        print(i, result["status"], result["reason"], round(result["duration"], 2), flush=True)
        if result["status"] == "paused":
            break
    else:
        meta["ended"] = now()
    save(base / "run.json", meta)
    if not defer_scoring:
        rescore(run, only_missing=True)
    return run


def rescore(run, only_missing=False, timeout=300):
    base = run_path(run)
    meta = load(base / "run.json")
    for i in meta["ids"]:
        folder = inside(base, base / i)
        pred = folder / "prediction.duckdb"
        if (
            only_missing
            and (folder / "score.json").exists()
            and load(folder / "score.json").get("score") is not None
        ):
            continue
        if not pred.exists() or meta["demo"] or meta["split"] == "local":
            continue
        try:
            start = time.monotonic()
            score = score_one(folder, i, pred, timeout=timeout)
            save(folder / "score.json", dict(score=score, duration=time.monotonic() - start))
            print(i, "upstream evaluator", score, flush=True)
        except (OSError, RuntimeError, duckdb.Error, subprocess.TimeoutExpired) as e:
            save(folder / "score.json", dict(score=None, error=type(e).__name__))
            print(i, "unscored", type(e).__name__, flush=True)


def score_controls(run, timeout=900):
    """Run the original database through the same grader only for credited predictions."""
    import filecmp

    base = run_path(run)
    meta = load(base / "run.json")
    if meta["demo"] or meta["split"] == "local":
        return
    for task in meta["ids"]:
        folder = inside(base, base / task)
        dest = folder / "control.json"
        if dest.is_file():
            continue
        credited = any(
            (folder / f).is_file() and load(folder / f).get("score") == 1
            for f in ("score.json", "first_score.json")
        )
        if not credited:
            continue
        db = inside(EXAMPLES, EXAMPLES / task / (task[:-3] + ".duckdb"))
        if not db.is_file():
            continue
        same = next(
            (
                stem
                for stem in ("prediction", "first")
                if (folder / (stem + ".duckdb")).is_file()
                and (folder / ("score.json" if stem == "prediction" else "first_score.json")).is_file()
                and filecmp.cmp(db, folder / (stem + ".duckdb"), shallow=False)
            ),
            None,
        )
        if same:
            score = load(folder / ("score.json" if same == "prediction" else "first_score.json"))[
                "score"
            ]
        else:
            score = score_one(folder / "original", task, db, timeout=timeout)
        save(dest, dict(score=score, source="identical_" + same if same else "original"))

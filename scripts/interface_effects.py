"""Replay intermediate SQL on the original inputs. No hosted calls or outcome-based selection."""

import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import interface_trial as trial
import score_interface as study
import score_public
from check_freeze import digest
from score_context import stats
from score_grounded import paired, project
from score_planning import grade, validate
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.contextual.runner import execute, sql_file
from sql_engineering_agent.interface.preflight import check
from sql_engineering_agent.provider import Config

OUT = study.OUT.with_name("effects.json")
STAGES = ("baseline", "baseline_local", "draft", "local", "interface")


def answer(path, name):
    match = [a["sql"] for a in load(path / "answers.json")["answers"] if a["model"] == name]
    if len(match) != 1:
        raise ValueError("Expected exactly one proposal")
    return match[0]


def replay(job, index, cfg):
    e, root, _ = job
    task = root / "tasks" / e["name"]
    trial.verify_task(e, task)
    folder = trial.location(job, "interface")
    contract = load(folder / "contract.json")
    raw = {arm: answer(trial.tasks.ROOT / "batches" / arm / str(index), e["name"]) for arm in trial.ARMS}
    sql = dict(baseline=raw["baseline"], draft=raw["interface"])
    db = folder / "task/inputs.duckdb"
    sql["baseline_local"], _ = check(db, sql["baseline"], contract)
    sql["local"], audit = check(db, sql["draft"], contract)
    selection = load(folder / "selection.json")
    if audit != selection["first"]:
        raise ValueError("Preflight drift")
    sql["interface"] = sql["local"]
    if selection["accepted"]:
        fix = answer(folder / "repair", e["name"])
        sql["interface"], audit = check(db, fix, contract)
        if audit != selection["revision"]:
            raise ValueError("Revision drift")
    cache = {}
    for arm in trial.ARMS:
        dest = trial.location(job, arm) / "initial"
        cache[sql[arm]] = dest
        if (dest / "prediction.json").exists() and load(dest / "prediction.json") != {
            "models/" + e["name"] + ".sql": sql_file(sql[arm])
        }:
            raise ValueError("Executed SQL differs from selected proposal")
    paths = {}
    for stage, statement in sql.items():
        if stage in trial.ARMS:
            continue
        if statement not in cache:
            dest = folder / "replay" / stage
            if not (dest / "checkpoint.json").exists():
                execute(folder / "task", contract, statement, dest, cfg)
            cache[statement] = dest
        paths[stage] = cache[statement]
    return paths


def score(rows):
    cfg = Config(**load(trial.previous.prior.generation.LOCK)["config"])
    jobs = [(i, job) for i, pair in enumerate(trial.schedule()) for job in pair]
    with ThreadPoolExecutor(max_workers=2) as pool:
        work = [pool.submit(replay, job, i, cfg) for i, job in jobs]
    results = []
    for (_, job), future, r in zip(jobs, work, rows, strict=True):
        e, root, source = job
        with tempfile.TemporaryDirectory(dir=root) as tmp, project(root, source.parent):
            expected = score_public.materialize(e, Path(tmp))
            results.append(
                dict(
                    repo=e["repo"],
                    task=e["name"],
                    **{
                        k: grade(path, False, Path(tmp), r["task"], expected)
                        for k, path in future.result().items()
                    },
                )
            )
    return results


def summarize(rows, intermediate):
    arms = {k: [] for k in STAGES}
    for orig, item in zip(rows, intermediate, strict=True):
        if set(item) != {"repo", "task", "baseline_local", "draft", "local"} or any(
            orig[k] != item[k] for k in ("repo", "task")
        ):
            raise ValueError("Mismatched cases")
        for stage in STAGES:
            result = (orig if stage in trial.ARMS else item)[stage]
            validate(dict(**result, requests=0, tokens=0, usd=0, seconds=0), item["task"])
            arms[stage].append(dict(repo=item["repo"], task=item["task"], **result))
        if not orig["accepted"] and orig["interface"] != item["local"]:
            raise ValueError("Unexpected change without revision")
    comparisons = [
        ("baseline", "baseline_local"),
        ("baseline", "draft"),
        ("draft", "local"),
        ("local", "interface"),
    ]
    return dict(
        study=digest(study.OUT),
        summary={k: stats([dict(result=v) for v in values], "result") for k, values in arms.items()},
        transitions={a + "-" + b: paired(arms[a], arms[b]) for a, b in comparisons},
        cases=intermediate,
    )


def run(verify):
    study.run(True)
    rows = load(study.OUT)["cases"]
    data = load(OUT)["cases"] if verify else score(rows)
    result = summarize(rows, data)
    if verify and result != load(OUT):
        raise ValueError("Replay drift")
    if not verify:
        save(OUT, result)
    print({k: (v["strict"], v["covered"]) for k, v in result["summary"].items()})


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--verify"]):
        raise SystemExit("Use --verify or no arguments")
    run(bool(sys.argv[1:]))

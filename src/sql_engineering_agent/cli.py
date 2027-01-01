"""CLI entry point."""

import argparse
import json
import uuid
from dataclasses import asdict
from pathlib import Path

from .agent import VARIANTS, now, save, solve
from .dataset import EXAMPLES, setup, tasks
from .evaluation import RUNS, evaluate, rescore, run_path, score_controls
from .metrics import report
from .provider import Gemini, Ledger, configuration
from .repository import Catalog, inspect_repo, project_root

DEFAULT = "v1"


def local(args):
    folder = project_root(args.project.resolve())
    db = args.database.resolve()
    if not db.is_file() or db.suffix != ".duckdb":
        raise ValueError("Expected an existing DuckDB file")
    run = uuid.uuid4().hex[:12]
    base = run_path(run)
    base.mkdir(parents=True)
    cfg, key = configuration()
    meta = dict(
        run_id=run,
        variant=args.variant,
        config=asdict(cfg),
        split="local",
        ids=["local"],
        revision=None,
        started=now(),
        demo=False,
        model=cfg.model,
        assets="local",
        ended=None,
    )
    save(base / "run.json", meta)
    print("run", run, flush=True)
    state = solve(
        run,
        "local",
        args.objective,
        folder,
        db,
        base / "local",
        args.variant,
        Gemini(cfg, key, Ledger(RUNS / "budget.sqlite", cfg)),
    )
    meta["ended"] = now()
    save(base / "run.json", meta)
    print(state["status"], state["reason"], base / "local/prediction.json")


def main(argv=None):
    root = argparse.ArgumentParser(prog="sql-agent")
    sub = root.add_subparsers(dest="cmd", required=True)
    for cmd in (
        "setup",
        "inspect",
        "contract",
        "run",
        "demo",
        "local",
        "evaluate",
        "score",
        "report",
        "dashboard",
        "budget",
    ):
        p = sub.add_parser(cmd)
        if cmd in ("setup", "evaluate"):
            p.add_argument("--split", choices=("dev", "test", "all"), default="dev")
            p.add_argument("--limit", type=int)
        if cmd == "setup":
            p.add_argument("--source", choices=("repo", "drive", "mirror"), default="drive")
        if cmd == "setup":
            p.add_argument("--task")
        if cmd in ("inspect", "run"):
            p.add_argument("--task", required=True)
        if cmd in ("run", "evaluate", "demo", "local"):
            p.add_argument("--variant", choices=VARIANTS, default="v2" if cmd == "demo" else DEFAULT)
        if cmd == "contract":
            p.add_argument(
                "--grounded",
                action="store_true",
                help="Profile date formats and resolve partial staging declarations",
            )
        if cmd in ("local", "contract"):
            p.add_argument("--project", type=Path, required=True)
            p.add_argument("--database", type=Path, required=True)
            p.add_argument("--objective", required=True)
        if cmd == "evaluate":
            p.add_argument("--resume")
            p.add_argument("--defer-scoring", action="store_true")
            p.add_argument("--rerun-failed", action="store_true")
        if cmd == "score":
            p.add_argument("--run-id", required=True)
            p.add_argument("--only-missing", action="store_true")
            p.add_argument("--controls", action="store_true")
            p.add_argument("--timeout", type=int, default=300)
        if cmd == "report":
            p.add_argument("--run-id", required=True, nargs="+")
            p.add_argument("--output", type=Path)
        if cmd == "dashboard":
            p.add_argument("--port", type=int, default=8000)
        if cmd == "budget":
            p.add_argument("--tasks", type=int, default=68)
            p.add_argument("--variants", type=int, default=1)
            p.add_argument("--calls", type=int, default=2)
    a = root.parse_args(argv)
    if getattr(a, "limit", None) is not None and a.limit < 1:
        root.error("--limit must be positive")
    if a.cmd in ("inspect", "run") and a.task not in tasks():
        root.error("Unknown task")
    if a.cmd == "setup":
        setup(a.source, a.split, a.limit, a.task)
    if a.cmd == "demo":
        evaluate(variant=a.variant, demo=True)
    if a.cmd == "contract":
        from .contracts import inspect_contract

        if not a.database.is_file() or a.database.suffix != ".duckdb":
            root.error("Expected an existing DuckDB file")
        print(
            json.dumps(
                inspect_contract(a.project, a.database, a.objective, grounded=a.grounded),
                indent=2,
                default=str,
            )
        )
    if a.cmd == "local":
        local(a)
    if a.cmd == "inspect":
        path = EXAMPLES / a.task
        db = path / (a.task[:-3] + ".duckdb")
        print(
            json.dumps(
                dict(
                    objective=tasks()[a.task],
                    repository=inspect_repo(path, tasks()[a.task]),
                    schema=Catalog().load(db) if db.exists() else None,
                ),
                indent=2,
                default=str,
            )
        )
    if a.cmd == "run":
        evaluate("single", a.variant, ids=[a.task])
    if a.cmd == "evaluate":
        if a.rerun_failed and not a.resume:
            root.error("--rerun-failed requires --resume")
        evaluate(
            a.split,
            a.variant,
            a.limit,
            resume=a.resume,
            failed=a.rerun_failed,
            defer_scoring=a.defer_scoring,
        )
    if a.cmd == "score":
        rescore(a.run_id, a.only_missing, a.timeout)
        if a.controls:
            score_controls(a.run_id, a.timeout)
    if a.cmd == "report":
        print(report(a.run_id, a.output or run_path(a.run_id[0]) / "report"))
    if a.cmd == "budget":
        cfg, _ = configuration()
        calls = a.tasks * a.variants * a.calls
        maximum = min(calls * (cfg.retries + 1), a.tasks * a.variants * cfg.per_task)
        print(
            json.dumps(
                dict(
                    **Ledger(RUNS / "budget.sqlite", cfg).usage(),
                    planned=calls,
                    with_retries=maximum,
                    upper_estimate_usd=maximum * cfg.cost(cfg.max_input, cfg.max_output),
                ),
                indent=2,
            )
        )
    if a.cmd == "dashboard":
        import uvicorn

        uvicorn.run("sql_engineering_agent.api:app", host="127.0.0.1", port=a.port)


if __name__ == "__main__":
    main()

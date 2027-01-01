"""Freeze and apply a second pass to archived single-model proposals without reading grades."""

import sys
from pathlib import Path
from dataclasses import asdict

import public_models as public
import transfer_study as transfer
from check_freeze import digest
from grounded_study import FREEZE, release, verify_task
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.provider import Gemini, Ledger, configuration
from sql_engineering_agent.review.runner import review

LOCK = Path("configs/review_release.json")
PACKAGE = Path("src/sql_engineering_agent/review")


def manifest(cfg):
    files = sorted(PACKAGE.glob("*.py")) + [
        Path("scripts/review_study.py"),
        FREEZE,
        public.LOCK,
        transfer.LOCK,
    ]
    return dict(config=asdict(cfg), files={p.as_posix(): digest(p) for p in files})


def tasks():
    for label, lock in [("paired", public.LOCK), ("transfer", transfer.LOCK)]:
        for e in load(lock)["cases"]:
            slug = e["repo"].split("/")[1]
            if label == "paired":
                root = public.ROOT
                context = public.DATA / slug
            else:
                root = transfer.ROOT / slug
                context = transfer.ROOT / "sources" / slug
            yield label, e, root, context


def run():
    cfg, key = configuration()
    if load(LOCK) != manifest(cfg) or release(cfg) != load(FREEZE):
        raise ValueError("Release mismatch")
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for label, e, root, context in tasks():
        name = e["name"]
        dest = root / "review" / name
        task = root / "tasks" / name
        verify_task(e, task)
        if (dest / "selected.json").exists():
            continue
        result = review(
            context,
            root / "grounded" / name,
            task / "inputs.duckdb",
            dest,
            name,
            client,
            run_id="review-" + context.name,
        )
        print(label, name, result["decision"], flush=True)
        if result.get("status") == "paused":
            return


if __name__ == "__main__":
    if sys.argv[1:] == ["freeze"] and not LOCK.exists():
        save(LOCK, manifest(configuration()[0]))
    elif sys.argv[1:] == ["infer"]:
        run()
    else:
        raise SystemExit("Use freeze (once) or infer")

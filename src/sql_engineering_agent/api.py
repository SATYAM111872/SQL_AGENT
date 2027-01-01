"""Loopback dashboard and a deliberately small authenticated task API."""

import os
import secrets
import threading
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .agent import load
from .cli import DEFAULT
from .dataset import records, tasks
from .evaluation import RUNS, evaluate, run_path
from .metrics import rows, summary
from .provider import Ledger, configuration

app = FastAPI(title="SQL engineering agent")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
lock = threading.Lock()


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str = Field(pattern=r"^[a-z0-9_]{1,80}$")
    variant: Literal["v0", "v1", "v2", "v3", "v4", "v5", "v6", "v7", "v8", "v9"] = DEFAULT


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/tasks/run")
def run_task(request: Task, authorization: str = Header(default="")):
    token = os.environ.get("SQL_AGENT_API_TOKEN")
    if not token or not secrets.compare_digest(authorization.encode(), ("Bearer " + token).encode()):
        raise HTTPException(403, "Task execution requires a configured bearer token")
    if request.task not in tasks():
        raise HTTPException(404)
    if not lock.acquire(False):
        raise HTTPException(409, "Runner busy")
    try:
        return {"run_id": evaluate("single", request.variant, ids=[request.task])}
    finally:
        lock.release()


def get_run(run_id):
    try:
        path = run_path(run_id)
        return load(path / "run.json")
    except (ValueError, OSError):
        raise HTTPException(404, "Unknown run") from None


@app.get("/runs")
def runs():
    cfg, _ = configuration()
    result = []
    for path in sorted(RUNS.glob("*/run.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        run = path.parent.name
        meta = get_run(run)
        result.append(
            dict(
                id=run,
                variant=meta["variant"],
                split=meta["split"],
                model=meta["model"],
                metrics=summary(rows(run)),
            )
        )
    return dict(budget=Ledger(RUNS / "budget.sqlite", cfg).usage(), runs=result)


@app.get("/runs/{run_id}")
def detail(run_id: str):
    meta = get_run(run_id)
    return {"run": meta, "tasks": rows(run_id)}


@app.get("/runs/{run_id}/metrics")
def metrics(run_id: str):
    get_run(run_id)
    return summary(rows(run_id))


@app.get("/runs/{run_id}/trace")
def trace(run_id: str, task: str | None = None):
    ids = get_run(run_id)["ids"]
    if task and task not in ids:
        raise HTTPException(404)
    entries = []
    for i in ids:
        path = run_path(run_id) / i / "trace.jsonl"
        if (not task or task == i) and path.exists():
            entries.extend(records(path))
    return entries


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return Path(__file__).with_name("dashboard.html").read_text(encoding="utf8")

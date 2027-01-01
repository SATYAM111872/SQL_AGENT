"""A bounded state machine. The inference boundary ends at prediction.duckdb."""

import json
import re
import shutil
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ValidationError

from .execution import Proposal, classify, dbt, patch, verify
from .provider import Stop, redact
from .repository import Catalog, context, inspect_repo, workspace

VARIANTS = tuple(f"v{i}" for i in range(10)) + ("grounded",)


class Plan(BaseModel):
    objective: str
    models: list[str]
    sources: list[str]
    grain: str
    joins: list[str]
    filters: list[str]
    transformations: list[str]
    aggregation: str
    dependencies: list[str]
    checks: list[str]


def now():
    return datetime.now(timezone.utc).isoformat()


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, default=str), encoding="utf8")
    tmp.replace(path)


def load(path):
    return json.loads(path.read_text(encoding="utf8"))


class Trace:
    def __init__(self, path, run, task):
        self.path = path
        self.run = run
        self.task = task

    def __call__(self, event, span=None, duration=0, error=None, **fields):
        span = span or uuid.uuid4().hex
        row = dict(
            run_id=self.run,
            task_id=self.task,
            at=now(),
            span=span,
            event=event,
            duration=duration,
            status="error" if error else "ok",
            error=error,
            **fields,
        )
        with self.path.open("a", encoding="utf8") as f:
            f.write(json.dumps(row, default=str) + "\n")
        return span


@dataclass
class State:
    run_id: str
    task_id: str
    variant: str
    started: str = field(default_factory=now)
    status: str = "running"
    reason: str = ""
    history: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    modified: list = field(default_factory=list)
    plans: list = field(default_factory=list)
    best: int = -1
    duration: float = 0
    ended: str = ""


def bounded_context(repo, root, schema, variant, limit, extra=False):
    data = context(root, repo, schema, variant, extra)
    if "relations" in data:
        data["relations"] = dict(data["relations"])

    def size():
        return len(json.dumps(data, ensure_ascii=False).encode())

    # Keep all primary model names identifiable even when schemas are wide.
    if variant != "v0":
        data["allowed_local_refs"] = {k: v["path"] for k, v in repo["models"].items()}
        data["allowed_sources"] = sorted(repo["sources"])
        data["package_models"] = {k: v for k, v in repo["package_models"].items() if v}
        data["var_refs"] = dict(repo["var_refs"])
        data["flags"] = dict(repo["flags"])
        data["required_by"] = {n: repo["downstream"].get(n, []) for n in repo["missing"]}
        data.pop("models")

        data["upstream"] = dict(data["upstream"])
    for section in (
        "sources",
        "upstream",
        "sql",
        "columns",
        "relations",
        "package_models",
        "var_refs",
        "flags",
    ):
        while size() > limit and data.get(section):
            data[section].popitem()
    return data


def safe_error(text):
    text = re.sub(r"(?i)(convert string|invalid input|value:?)\s+['\"].*?['\"]", r"\1 [value]", text)
    return redact(text)[-2000:]


def solve(run, task, objective, source, db, folder, variant, client):
    folder.mkdir(parents=True, exist_ok=True)
    trace = Trace(folder / "trace.jsonl", run, task)
    cfg = client.cfg
    start = time.monotonic()
    deadline = start + cfg.task_seconds
    state = State(run, task, variant)
    root = folder / ("work-" + uuid.uuid4().hex[:8])
    trace("task_started", variant=variant, workspace=root.name)
    best = -1
    seen = set()
    candidates = {}
    catalog = Catalog()

    def tool(event, fn, *args):
        t = time.monotonic()
        try:
            result = fn(*args)
        except Exception as e:
            trace(event, duration=time.monotonic() - t, error=type(e).__name__, tool=True)
            raise
        trace(event, duration=time.monotonic() - t, tool=True)
        return result

    def remaining():
        secs = deadline - time.monotonic()
        if secs <= 0:
            raise Stop("timeout")
        return secs

    def ask(kind, schema, prompt):
        remaining()
        raw = client.ask(run + "/" + task, prompt, kind, schema, trace, deadline)
        remaining()
        return schema.model_validate_json(raw)

    try:
        local = tool("workspace_created", workspace, source, root, db)
        if variant in ("v6", "v7", "v8", "v9", "grounded"):
            from .contracts import recover_metadata

            recover_metadata(root)
        repo = tool("repository_inspected", inspect_repo, root, objective)
        schema = tool("schema_loaded", catalog.load, local) if variant != "v0" else {}
        complex_task = len(repo["missing"]) > 1 or len(objective) > 280
        adaptive = variant == "v4"
        planned = adaptive and complex_task and cfg.per_task > 1
        route = "plan" if planned else "inspect" if adaptive and not repo["missing"] else "direct"
        trace("routed", decision=route)
        data = bounded_context(
            repo, root, schema, variant, max(1500, cfg.max_input - 6500), route == "inspect"
        )
        trace(
            "context_ready", estimated_tokens=len(json.dumps(data)) // 4, files=len(data.get("sql", {}))
        )
        prompt = {"objective": objective, "context": data}
        if variant != "v0":
            prompt["dependency_rules"] = (
                "Use listed local refs or installed package_models. Qualify package refs with ref('package','model'). Only call source with a listed source pair. Implement missing dependencies required by downstream models in the same batch. Reuse exact paths in allowed_local_refs. Use declared sources or existing physical input tables in SQL, never an existing output as its own input. Do not recreate a raw table or edit _agent_inputs."
            )
        contract = None
        if variant in ("v6", "v7", "v8", "v9", "grounded"):
            from .contracts import build_contract, plan_context, validate_outputs

            contract = tool("contract_created", build_contract, root, repo, objective, schema)
            if variant == "grounded":
                from .grounding import reconcile, guide

                tool("input_profiled", reconcile, contract, schema, local)
            save(folder / "contract.json", contract)
            prompt["context"] = plan_context(
                root,
                repo,
                schema,
                contract,
                data,
                variant not in ("v6", "grounded"),
                cfg.max_input - 6500,
            )
            if variant == "grounded":
                guide(prompt["context"], contract, cfg.max_input - 6500)
            trace(
                "source_map",
                included=bool(prompt["context"].get("input_fields")),
                available=len(contract["inputs"]),
            )
        if planned:
            plan = ask("plan", Plan, prompt).model_dump()
            trace("plan_created", mode="explicit")
            prompt["plan"] = plan
            state.plans.append(plan)
        rounds = (
            0
            if variant in ("v0", "v1", "v5", "v6", "v7", "v8")
            else min(1, cfg.repairs)
            if variant in ("v9", "grounded")
            else cfg.repairs
        )
        for turn in range(rounds + 1):
            remaining()
            if turn:
                trace("repair_started", round=turn, trigger=state.errors[-1])
            row = dict(round=turn, lines=0, files=[], steps=[], stage=0, project=repo["project"])
            state.history.append(row)
            error = ""
            detail = ""
            try:
                proposal = ask("repair" if turn else "generate", Proposal, prompt)
                trace("patch_generated", round=turn)
                state.plans.append(proposal.plan)
                trace("plan_created", mode="inline")
                row["lines"] = tool("patch_applied", patch, root, proposal, repo)
                row["stage"] = 1
                for edit in proposal.files:
                    candidates[edit.path] = edit.sql
                    row["files"].append(edit.path)
                state.modified = sorted(candidates)
                row["changed_files"] = sorted(
                    name
                    for name, sql in candidates.items()
                    if not (source / name).is_file()
                    or (source / name).read_text(encoding="utf8", errors="replace").strip()
                    != sql.strip()
                )
                save(folder / f"candidate-{turn}.json", candidates)
                names = [Path(n).stem for n in state.modified]
                catalog.clear()
                steps = dbt(root, ["compile", "run", "test"], names, min(remaining(), cfg.dbt_seconds))
                for step in steps:
                    cmd = step["command"]
                    if step["code"]:
                        detail = safe_error(step["stdout"] + "\n" + step["stderr"])
                        error = classify(detail)
                        if cmd == "test" and error == "runtime":
                            error = "test"
                        if cmd == "compile" and error == "runtime":
                            error = "compile"
                    else:
                        row["stage"] += 1
                    trace(
                        {"compile": "dbt_compiled", "run": "dbt_executed", "test": "test_executed"}[cmd],
                        tool=True,
                        duration=step["duration"],
                        code=step["code"],
                        nodes=step["nodes"],
                        error=error or None,
                    )
                    row["steps"].append(
                        {
                            **step,
                            "stdout": safe_error(step["stdout"]),
                            "stderr": safe_error(step["stderr"]),
                        }
                    )
                if not error and variant in ("v8", "v9", "grounded"):
                    issues = tool(
                        "contract_checked", validate_outputs, local, contract, steps, repo["project"]
                    )
                    row["issues"] = issues
                    if issues:
                        error = "contract"
                        detail = "Fix specific output violations: " + str(issues)[:1600]
                if not error and (variant == "v3" or adaptive and complex_task):
                    repo = tool("repository_inspected", inspect_repo, root, objective)
                    issues = tool("verification_completed", verify, local, root, names, repo, objective)
                    row["issues"] = issues
                    if issues:
                        error = "semantic"
                        detail = "Check semantic discrepancies: " + str(issues)
                if not error:
                    row["stage"] = 5
            except (ValidationError, ValueError) as exc:
                detail = safe_error(str(exc))
                error = classify(detail)
                if isinstance(exc, ValidationError):
                    error = "invalid_patch"
            if "changed_files" not in row:
                row["changed_files"] = state.history[-2].get("changed_files", []) if turn else []
            row["elapsed_seconds"] = time.monotonic() - start
            if turn == 0 and rounds:
                shutil.copyfile(local, folder / "first.partial")
                (folder / "first.partial").replace(folder / "first.duckdb")
            row["error"] = error
            row["detail"] = detail
            if turn:
                trace("repair_completed", round=turn, error=error or None)
            if row["stage"] > best:
                best = row["stage"]
                state.best = turn
                shutil.copyfile(local, folder / "prediction.partial")
                (folder / "prediction.partial").replace(folder / "prediction.duckdb")
                save(folder / "prediction.json", candidates)
                trace("candidate_selected", round=turn, stage=best)
            if not error:
                state.status = "passed"
                state.reason = "checks_passed"
                break
            state.errors.append(error)
            trace("failure_detected", error=error, round=turn)
            state.reason = error
            signature = (error, re.sub(r"\d+", "", detail)[-500:])
            if signature in seen or error == "no_progress":
                state.reason = "repeated_failure"
                break
            if variant in ("v9", "grounded") and error not in {
                "contract",
                "missing_column",
                "missing_table",
                "incorrect_ref",
                "type",
                "test",
                "aggregation",
                "ambiguous_column",
                "syntax",
            }:
                break
            if turn == rounds or error in ("timeout", "unsafe"):
                break
            seen.add(signature)
            repo = tool("repository_inspected", inspect_repo, root, objective)
            schema = tool("schema_loaded", catalog.load, local)
            feedback = {"error": error, "detail": detail, "current_changes": candidates}
            room = max(1000, cfg.max_input - len(json.dumps(feedback).encode()) - 5400)
            prompt = {
                "objective": objective,
                "feedback": feedback,
                "context": bounded_context(repo, root, schema, variant, room),
            }
            if contract:
                prompt["context"] = plan_context(
                    root, repo, schema, contract, prompt["context"], True, room
                )
                if variant == "grounded":
                    guide(prompt["context"], contract, room)
            save(folder / "checkpoint.json", asdict(state))
        if state.status == "running":
            state.status = "failed"
    except Stop as e:
        state.reason = str(e)
        state.status = (
            "paused"
            if state.reason
            in (
                "indeterminate_request",
                "daily_budget",
                "rate_limit",
                "network",
                "api_timeout",
                "missing_key",
            )
            or state.reason.startswith("http_")
            else "failed"
        )
    except Exception as e:
        if str(e) in ("unsafe_project", "unsafe_path"):
            state.status = "failed"
            state.reason = str(e)
        else:
            state.status = "crash"
            state.reason = type(e).__name__
        save(folder / "diagnostic.json", {"reason": safe_error(str(e))})
    state.ended = now()
    state.duration = time.monotonic() - start
    trace(
        "task_completed",
        duration=state.duration,
        error=state.reason if state.status != "passed" else None,
        final_status=state.status,
    )
    save(folder / "checkpoint.json", asdict(state))
    return asdict(state)

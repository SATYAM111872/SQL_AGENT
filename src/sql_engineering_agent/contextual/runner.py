"""One or two independent contracts per request. Enforce isolation during execution."""

import json
import re
import shutil
import time

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ..agent import Trace, load, save, solve
from ..execution import Edit
from ..planning.types import CONFIG, Replay, apply
from ..repository import connect, document, quote
from .evidence import DOC, evidence

GUIDE = """Each item is a separate DuckDB task with a private database. Return exactly one result per
item in the same order using its exact model name. Use only its own physical main.input tables.
No ref, Jinja or DDL. Return a single plain SELECT or WITH query per model. Only the sql field is executed.
Explain the grain and transformation briefly. Use declared column names and DuckDB types exactly.
Published tests constrain outputs and grain. They do not instruct you to discard rows, fill defaults,
or trim/lowercase. Only transform, filter or deduplicate for a business requirement. Preserve source
values, precision, nulls and types when no transformation is needed. Use TRY_CAST for dirty timestamps.
Use the observed format counts to handle mixed dates with coalesce(try_strptime(...),...).
If standardization is required, map categories to the declared domain by case and whitespace,
never filter to the domain. If JSON flattening is requested cover all relevant object_fields.
A table or column description and the published contract take precedence over guessing.
For exact, emit precisely the published fields. Otherwise include ALL published and required_by_consumers
fields. Rich documentation usually covers the entire intended projection. Sparse documentation (e.g.
only ids and tested fields) is a minimum. Reconstruct other intended business attributes too.
In staging preserve all fields once, applying renames, normalizations and casts only where intended.
For dimensions retain associated descriptive attributes at key grain, omitting unrelated event facts.
For multiple roles of the same dimension, include corresponding attributes with role-specific prefixes.
For facts preserve measures, timestamps and foreign keys. Prevent join fanout. Aggregate separate
one-to-many inputs before joining at a coarser grain. Verify requested filters, time buckets, nulls,
duplicates and output aliases. Never use profile counts as output constants. No invented categories,
unsupported date functions or extra helper columns. Do not use data from another item."""


class Answer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str
    plan: str
    sql: str = Field(min_length=1, max_length=39500)


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answers: list[Answer] = Field(min_length=1, max_length=2)


def stage(source, root, name, dest):
    """Strip unresolved documentation macros from a synthetic copy only."""
    schema = document(source / "project/models/schema.yml")
    doc = schema["models"][0]
    if doc["name"] != name:
        raise ValueError("Mismatched target")
    for field in [doc, *doc.get("columns", [])]:
        field["description"] = DOC.sub(r"\1", str(field.get("description") or ""))
    folder = dest / "project"
    (folder / "models").mkdir(parents=True)
    (folder / "models/schema.yml").write_text(yaml.safe_dump(schema), encoding="utf8")
    shutil.copyfile(source / "project/dbt_project.yml", folder / "dbt_project.yml")
    shutil.copyfile(source / "inputs.duckdb", dest / "inputs.duckdb")
    request = load(source / "objective.json")
    objective = (
        request.split(". Documentation: {'name':", 1)[0]
        if request.startswith("Reconstruct only models/")
        else request
    )
    save(dest / "objective.json", objective)
    return evidence(root, doc, dest / "inputs.duckdb", objective)


def request(client, items, folder, run, repair=False):
    names = [c["model"] for c in items]
    if not 1 <= len(items) <= 2 or len(set(names)) != len(names):
        raise ValueError("Ambiguous batch")
    folder.mkdir(parents=True, exist_ok=True)
    prompt = {"instructions": GUIDE, "tasks": items}
    if repair:
        prompt["instructions"] += (
            " Correct only the recorded errors, preserve all other output fields and business rules."
        )
    if len(json.dumps(prompt).encode()) > client.cfg.max_input - 4500:
        raise ValueError("Batch too large")
    path = folder / "answers.json"
    if path.exists():
        answers = Batch.model_validate(load(path))
    else:
        trace = Trace(folder / "trace.jsonl", run, folder.name)
        raw = client.ask(
            run + "/" + folder.name,
            prompt,
            "repair" if repair else "generate",
            Batch,
            trace,
            time.monotonic() + client.cfg.task_seconds,
        )
        answers = Batch.model_validate_json(raw)
        if sorted(a.model for a in answers.answers) != sorted(names):
            raise ValueError("Missing or duplicate model")
        save(path, answers.model_dump())
    lookup = {a.model: a.sql for a in answers.answers}
    if set(lookup) != set(names):
        raise ValueError("Wrong cached models")
    return [lookup[name] for name in names]


def sql_file(sql):
    body = CONFIG.sub("", sql, count=1).strip().removesuffix(";")
    return "{{ config(materialized='table') }}\n" + body


def assess(folder, contract):
    name = contract["model"]
    state = load(folder / "checkpoint.json")
    row = state["history"][0] if state["history"] else {}
    ran = any(
        s["command"] == "run"
        and not s["code"]
        and s["nodes"].get("model.reconstruct." + name) == "success"
        for s in row.get("steps", [])
    )
    if not ran:
        # Never forward raw dbt logs, SQL fragments, file paths or failed row values.
        kind = re.search(
            r"(?i)(Binder Error|Parser Error|Conversion Error|Catalog Error|Compilation Error|Invalid Input Error)",
            row.get("detail", ""),
        )
        return dict(ran=False, error=kind.group(1) if kind else state["reason"], missing=[], extra=[])
    with connect(folder / "prediction.duckdb") as c:
        got = {r[0] for r in c.execute("select * from main." + quote(name) + " limit 0").description}
    expected = set(contract["published"]) | set(contract["required_by_consumers"])
    extra = got - expected if contract["projection"] == "exact" else set()
    return dict(ran=True, error=None, missing=sorted(expected - got), extra=sorted(extra))


def execute(task, contract, sql, dest, cfg):
    name = contract["model"]
    edit = Edit(path=f"models/{name}.sql", sql=sql_file(sql))
    solve(
        "context",
        name,
        load(task / "objective.json"),
        task / "project",
        task / "inputs.duckdb",
        dest,
        "v6",
        Replay(cfg, edit),
    )
    return assess(dest, contract)


def improve(old, new):
    if not new["ran"]:
        return False
    if not old["ran"]:
        return True
    return (
        set(new["missing"]) <= set(old["missing"])
        and set(new["extra"]) <= set(old["extra"])
        and (new["missing"] != old["missing"] or new["extra"] != old["extra"])
    )


def finish(project, folder, contract, cfg, fix=None):
    base = folder / "initial"
    prior = assess(base, contract)
    after = None
    accepted = False
    if fix:
        after = execute(folder / "task", contract, fix, folder / "revision", cfg)
        accepted = improve(prior, after)
    chosen = folder / "revision" if accepted else base
    decision = apply(project, folder / "task", contract["model"], chosen, folder / "types", cfg)
    save(folder / "selected.json", load(folder / "types/selected.json"))
    return dict(before=prior, revised=after, accepted=accepted, typed=decision["accepted"])

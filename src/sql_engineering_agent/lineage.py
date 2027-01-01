"""Static source and column evidence for generation. Never execute model SQL."""

import re
from collections import defaultdict

import sqlglot
from sqlglot import exp

from .repository import inside, read
from .templates import template_sql


def projection(sql, repo):
    """Follow single-input CTE stars. Return no guess for opaque projections."""
    try:
        plain, _, _ = template_sql(sql, repo)
        query = sqlglot.parse_one(plain, read="duckdb")
    except (ValueError, sqlglot.errors.SqlglotError):
        return []
    if not isinstance(query, exp.Select):
        return []
    ctes = {cte.alias.lower(): cte.this for cte in query.ctes if not cte.args.get("alias").columns}
    seen = set()
    while isinstance(query, exp.Select):
        fields = query.expressions
        if not any(f.is_star for f in fields):
            names = [f.alias_or_name for f in fields if f.alias or isinstance(f, exp.Column)]
            return names if len(names) == len(fields) and len(set(names)) == len(names) else []
        if len(fields) != 1 or query.args.get("joins") or fields[0].sql() != "*":
            return []
        source = query.args.get("from_")
        if not source or not isinstance(source.this, exp.Table) or source.this.db:
            return []
        name = source.this.name.lower()
        if name in seen:
            return []
        seen.add(name)
        query = ctes.get(name)
    return []


def inputs(root, repo, schema, targets):
    """Describe public fields for dbt inputs without reading target relations."""
    hidden = {n.casefold() for n in targets}
    physical = defaultdict(list)
    for path, meta in schema.get("relations", {}).items():
        name = path.split(".")[-1]
        if name.casefold() not in hidden:
            physical[name].append(meta["columns"])
    available = {}

    def add(call, name, kind):
        if len(physical[name]) == 1:
            available[call] = {"from": kind, "columns": list(physical[name][0])}

    for name in repo["seeds"]:
        add(f"ref('{name}')", name, "seed")
    for pair, name in repo["sources"].items():
        source, table = pair.split(".", 1)
        add(f"source('{source}','{table}')", name, "source")
    for name, model in repo["models"].items():
        if name.casefold() in hidden:
            continue
        fields = projection(read(inside(root, root / model["path"])), repo)
        origin = "projection"
        if not fields:
            fields = repo["declarations"].get(name, {}).get("columns", [])
            origin = "documentation"
        if fields:
            available[f"ref('{name}')"] = {"from": origin, "columns": fields}
    return available


def enrich(root, repo, schema, contract):
    outputs = contract["outputs"]
    available = inputs(root, repo, schema, outputs)
    requested = {field for out in outputs.values() for field in out["columns"]}
    stage_inputs = set()
    for name, doc in outputs.items():
        if not name.startswith("stg_") or doc["enforced"]:
            continue
        if re.search(
            r"\b(only (?:the )?(?:listed |following )?(?:fields|columns)|exclude|omit|drop)\b",
            contract["request"],
            re.I,
        ):
            continue
        base = name[4:].split("__")[-1]
        candidates = [
            call
            for call, meta in available.items()
            if meta["from"] in ("source", "seed") and call.rsplit("'", 2)[-2] in (base, "raw_" + base)
        ]
        if len(candidates) != 1:
            continue
        call = candidates[0]
        fields = available[call]["columns"]
        if not fields:
            continue
        doc["staging_input"] = call
        doc["projection_mode"] = "minimum"
        doc["input_fields"] = fields
        stage_inputs.add(call)
        # A single raw id can correspond to a renamed, documented primary key.
        keys = [k[0] for k in doc["unique_keys"] if len(k) == 1 and k[0].endswith("_id")]
        if "id" in fields and len(keys) == 1 and keys[0] not in fields:
            doc["rename_hint"] = {"id": keys[0]}

    def priority(item):
        call, info = item
        return (
            call in stage_inputs,
            info["from"] == "projection",
            len(requested.intersection(info["columns"])),
        )

    selected = dict(sorted(available.items(), key=priority, reverse=True)[:18])
    joins = defaultdict(list)
    for call, info in selected.items():
        for col in info["columns"]:
            if col.endswith("_id"):
                joins[col].append(call)
    contract["inputs"] = selected
    contract["possible_joins"] = {k: v for k, v in joins.items() if len(v) > 1}
    return contract

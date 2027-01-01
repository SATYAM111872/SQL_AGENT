"""Conservative type proposals. All evidence is public metadata or generated values."""

import shutil
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import build_scope

from ..agent import load, save, solve
from ..execution import Edit
from ..planning.types import CONFIG, SCALAR, Replay, plan, preserved, rewrite
from ..repository import connect, document, quote, project_root
from ..review.evidence import collect, paths


def peer_types(project, name):
    """Keep only unambiguous declarations from *other* models in this project."""
    observed = defaultdict(set)
    for path in paths(project.resolve(), "models"):
        if path.suffix == ".sql":
            continue
        for model in document(path).get("models") or []:
            if model.get("name") == name:
                continue
            for field in model.get("columns") or []:
                if field.get("data_type"):
                    try:
                        observed[field["name"]].add(str(duckdb.sqltype(str(field["data_type"]))))
                    except duckdb.Error:
                        observed[field["name"]].add("unsupported")
    return {k: next(iter(v)) if len(v) == 1 else None for k, v in observed.items()}


def passthrough(sql):
    """Identify direct, unchanged names in the final SELECT. No guesses through CTEs."""
    try:
        query = sqlglot.parse_one(CONFIG.sub("", sql, count=1), read="duckdb")
    except sqlglot.errors.SqlglotError:
        return set()
    if not isinstance(query, exp.Select):
        return set()
    try:
        sources = build_scope(query).selected_sources
    except (sqlglot.errors.SqlglotError, AttributeError):
        return set()
    physical = {alias for alias, (_, source) in sources.items() if isinstance(source, exp.Table)}
    fields = set()
    for col in query.expressions:
        raw = col.this if isinstance(col, exp.Alias) else col
        if isinstance(raw, exp.Column) and raw.name == col.alias_or_name and not raw.is_star:
            if raw.table in physical or (not raw.table and len(sources) == len(physical) == 1):
                fields.add(raw.name)
    return fields


def propose(name, actual, declared, peers, direct):
    wanted = {}
    held = {}
    inferred = {}
    for k, typ in declared.items():
        if typ == actual.get(k) or k not in actual:
            continue
        if (
            k in direct
            and actual[k] in ("BIGINT", "HUGEINT")
            and typ in ("INTEGER", "SMALLINT", "TINYINT")
        ):
            held[k] = dict(observed=actual[k], declared=typ)
        else:
            wanted[k] = typ
    if name.startswith("stg_"):
        units = defaultdict(list)
        for field, typ in peers.items():
            if "_" in field:
                units[field.rsplit("_", 1)[1]].append(typ)
        for k, typ in actual.items():
            if k in declared or k not in direct or k == "id" or k.endswith(("_id", "_key", "_sk")):
                continue
            hint = peers.get(k)
            kind = "same_field"
            # Require distinct project fields using the same duration unit. Avoid ids and counts.
            if k not in peers and k.endswith(("_seconds", "_minutes", "_milliseconds")):
                group = units[k.rsplit("_", 1)[1]]
                if group.count("INTEGER") >= 4 and group.count("INTEGER") >= 0.8 * len(group):
                    hint = "INTEGER"
                    kind = "duration_unit"
            if (typ, hint) not in (("BIGINT", "INTEGER"), ("VARCHAR", "BOOLEAN"), ("TIMESTAMP", "DATE")):
                continue
            wanted[k] = hint
            inferred[k] = kind
    return dict(wanted=wanted, conflicts=held, inferred=inferred)


def review(project, task, name, base, folder, cfg):
    start = time.monotonic()
    folder.mkdir(parents=True, exist_ok=False)
    selected = load(base / "prediction.json")
    path = f"models/{name}.sql"
    sql = selected.get(path)
    audit = dict(
        wanted={}, conflicts={}, inferred={}, casts={}, skipped={}, accepted=False, reason="unchanged"
    )
    state = load(base / "checkpoint.json")
    prior = base / "prediction.duckdb"
    if (state["status"] == "passed" or state["reason"] == "contract") and list(selected) == [path]:
        try:
            project = project_root(project.resolve())
            info = collect(project, name)
            declared = {
                k: v["type"]
                for k, v in info["declared"].items()
                if v["type"] and SCALAR.fullmatch(v["type"])
            }
            peers = peer_types(project, name)
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                local = Path(tmp) / "inputs.duckdb"
                shutil.copyfile(prior, local)
                with connect(local) as c:
                    cols = c.execute("select * from main." + quote(name) + " limit 0").description
                    actual = {r[0]: str(r[1]) for r in cols}
                    audit.update(propose(name, actual, declared, peers, passthrough(sql)))
                    audit["casts"], audit["skipped"] = plan(c, name, audit["wanted"])
            if audit["casts"]:
                candidate = folder / "candidate"
                updated = Edit(path=path, sql=rewrite(sql, audit["casts"]))
                rebuilt = solve(
                    "type-review",
                    name,
                    load(task / "objective.json"),
                    task / "project",
                    task / "inputs.duckdb",
                    candidate,
                    "v6",
                    Replay(cfg, updated),
                )
                if rebuilt["status"] == "passed" and preserved(
                    prior, candidate / "prediction.duckdb", name, audit["casts"]
                ):
                    selected = load(candidate / "prediction.json")
                    audit.update(accepted=True, reason="verified")
                else:
                    audit["reason"] = "verification_failed"
        except (duckdb.Error, ValueError) as error:
            audit["reason"] = type(error).__name__
    audit["seconds"] = time.monotonic() - start
    save(folder / "selected.json", selected)
    save(folder / "decision.json", audit)
    return audit

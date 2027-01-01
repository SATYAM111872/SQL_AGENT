"""Recover project-specific money precision from independent SQL examples and input fields."""

from pathlib import Path
import re
import shutil
import tempfile
import time

import duckdb
import sqlglot
from sqlglot import exp

from ..agent import load, save, solve
from ..execution import Edit
from ..planning.types import Replay, plan, preserved, rewrite
from ..repository import SAFE, connect, document, quote, read
from ..review.evidence import REF, paths, collect


MONEY = re.compile(
    r"\b(?:price|amount|cost|revenue|spend|fee|sales value|order total|order value|usd|eur|gbp)\b", re.I
)
EXCLUDE = re.compile(
    r"\b(?:id|key|cents|minor units|rate|percent|pct|ratio|count|currency code|flag|tax rate|quantity|score)\b",
    re.I,
)
DECIMAL = re.compile(r"DECIMAL\((\d+),(\d+)\)")


def monetary(name, description=""):
    field = name.replace("_", " ")
    return bool(
        MONEY.search(field + " " + description)
        and not EXCLUDE.search(field)
        and not re.search(r"(?i)\b(?:minor units|cents)\b", description)
    )


def conventions(sql):
    """Use literal DECIMAL casts on monetary attributes. Do not render or run templates."""
    text = REF.sub(lambda m: '"' + m[1] + '"', sql)
    text = re.sub(r"{{\s*config\(.*?\)\s*}}", "", text, flags=re.S)
    if "{{" in text or "{%" in text:
        return set()
    try:
        tree = sqlglot.parse_one(text, read="duckdb")
    except sqlglot.errors.SqlglotError:
        return set()
    if not isinstance(tree, exp.Query):
        return set()
    found = set()
    for alias in tree.find_all(exp.Alias):
        if not isinstance(alias.this, exp.Cast) or not monetary(alias.alias):
            continue
        typ = alias.this.args["to"].sql(dialect="duckdb").replace(" ", "").upper()
        if DECIMAL.fullmatch(typ):
            found.add(typ)
    return found


def example_types(root, name, examples):
    allowed = set(examples)
    if name.casefold() in {x.casefold() for x in allowed} or any(not SAFE.fullmatch(x) for x in allowed):
        raise ValueError("A currency example must be a different model name")
    evidence = set()
    for p in paths(root.resolve(), "models"):
        if p.suffix == ".sql" and p.stem in allowed:
            evidence.update(conventions(read(p)))
            allowed.remove(p.stem)
    if allowed:
        raise ValueError("Unknown example model")
    return evidence


def advise(root, task, name, examples):
    sources = example_types(root, name, examples)
    with connect(task / "inputs.duckdb") as c:
        for (table,) in c.execute("show tables").fetchall():
            for k, typ, *_ in c.execute("select * from main." + quote(table) + " limit 0").description:
                if monetary(k) and DECIMAL.fullmatch(str(typ)):
                    sources.add(str(typ))
    if len(sources) != 1:
        return {}, sorted(sources)
    chosen = next(iter(sources))
    stated = collect(root.resolve(), name)["declared"]
    doc = document(task / "project/models/schema.yml")["models"][0]
    hints = {
        c["name"]: chosen
        for c in doc.get("columns") or []
        if monetary(c["name"], str(c.get("description") or ""))
        and not stated.get(c["name"], {}).get("type")
    }
    return hints, sorted(sources)


def eligible(name, typ):
    return name.startswith("stg_") and typ in ("DOUBLE", "FLOAT")


def apply_money(root, task, name, examples, chosen, dest, cfg, *, broad_replay=False):
    start = time.monotonic()
    dest.mkdir(parents=True, exist_ok=False)
    hints, evidence = advise(root, task, name, examples)
    result = dict(types=evidence, accepted=False, casts={}, skipped={}, reason="no_change")
    original = load(chosen / "prediction.json")
    path = f"models/{name}.sql"
    prior = chosen / "prediction.duckdb"
    if hints and list(original) == [path] and load(chosen / "checkpoint.json")["status"] == "passed":
        try:
            with tempfile.TemporaryDirectory(dir=dest) as tmp:
                local = Path(tmp) / "inputs.duckdb"
                shutil.copyfile(prior, local)
                with connect(local) as db:
                    cols = db.execute("select * from main." + quote(name) + " limit 0").description
                    allowed = {
                        k
                        for k, t, *_ in cols
                        if eligible(name, str(t))
                        or (
                            broad_replay and (str(t) in ("DOUBLE", "FLOAT") or DECIMAL.fullmatch(str(t)))
                        )
                    }
                    result["casts"], result["skipped"] = plan(
                        db, name, {k: t for k, t in hints.items() if k in allowed}
                    )
            if result["casts"]:
                sql = rewrite(original[path], result["casts"])
                candidate = dest / "candidate"
                state = solve(
                    "currency",
                    name,
                    load(task / "objective.json"),
                    task / "project",
                    task / "inputs.duckdb",
                    candidate,
                    "v6",
                    Replay(cfg, Edit(path=path, sql=sql)),
                )
                if state["status"] == "passed" and preserved(
                    prior, candidate / "prediction.duckdb", name, result["casts"]
                ):
                    result.update(accepted=True, reason="verified")
                    original = load(candidate / "prediction.json")
                else:
                    result["reason"] = "verification_failed"
        except (ValueError, duckdb.Error) as exc:
            result["reason"] = type(exc).__name__
    result["seconds"] = time.monotonic() - start
    save(dest / "decision.json", result)
    save(dest / "selected.json", original)
    return result

"""Opt-in projection and staging conventions. Keep every previous value recoverable."""

import re
from threading import Timer

import duckdb
import sqlglot
from sqlglot import exp

from ..grounding import SECRET
from ..interface.preflight import body, execute, violations
from ..planning.types import plan
from ..repository import quote

PRIVATE = re.compile(
    r"(?i)email|phone|address|birth|first_name|last_name|full_name|passport|national_id|"
    r"tax_id|personal|dob|salary|ip_address|bank_account|payment_card"
)


def expand(sql, contract):
    """Extend simple row-level projections, retaining the base side of enrichment joins."""
    model = contract["model"]
    if contract["projection"] == "exact" or not model.startswith(("dim_", "stg_", "int_")):
        return sql, []
    tree = sqlglot.parse_one(sql, read="duckdb")
    if (
        not isinstance(tree, exp.Select)
        or not tree.args.get("from_")
        or any(tree.args.get(k) for k in ("group", "distinct", "limit", "having", "qualify", "with_"))
        or tree.find(exp.AggFunc, exp.Star, exp.Subquery, exp.Window)
    ):
        return sql, []
    refs = [tree.args["from_"].this] + [j.this for j in tree.args.get("joins", [])]
    if any(not isinstance(t, exp.Table) or t.name not in contract["inputs"] for t in refs):
        return sql, []
    if model.startswith("int_") and "enrich" not in contract["description"].lower():
        return sql, []
    if model.startswith("dim_") and len(refs) != 1:
        return sql, []
    used = {x.alias_or_name.casefold() for x in tree.expressions}
    used.update(k.name.casefold() for x in tree.expressions for k in x.find_all(exp.Column))
    added = []
    for i, table in enumerate(refs):
        if i and (not model.startswith("int_") or not added):
            break
        for k in contract["inputs"][table.name]["columns"]:
            if k.casefold() in used or SECRET.search(k) or PRIVATE.search(k):
                continue
            tree.append("expressions", exp.column(k, table=table.alias_or_name, quoted=True))
            added.append(k)
            used.add(k.casefold())
    return (tree.sql(dialect="duckdb"), added) if added else (sql, [])


def staging_type(field, typ):
    if typ == "TIMESTAMP WITH TIME ZONE":
        return "TIMESTAMP"
    if typ == "BIGINT":
        if re.search(r"(?i)(^|_)code$", field):
            return "VARCHAR"
        if re.search(r"(?i)(^|_)(id|key|sk|number|cents|micros|hash|epoch|timestamp)$", field):
            return None
        if re.search(r"(?i)(^|_)(min|max|lower|upper|threshold|alarm|temperature|pressure)_", field):
            return "DOUBLE"
        return "INTEGER"
    if typ == "DOUBLE" and re.search(r"(?i)_(score|seconds|secs|minutes|hours|count)$", field):
        return "INTEGER"
    return None


def schema(con, name):
    return {c[0]: str(c[1]) for c in con.execute("select * from " + name + " limit 0").description}


def typed(con, sql, contract):
    if not contract["model"].startswith("stg_"):
        return sql, {}
    types = {}
    utc = {}
    for k, t in schema(con, "__proposal").items():
        if contract["published"].get(k, {}).get("type"):
            continue
        target = staging_type(k, t)
        if not target:
            continue
        if t == "TIMESTAMP WITH TIME ZONE":
            if con.execute(f"select count({quote(k)}) from __proposal").fetchone()[0]:
                utc[k] = dict(to=target, **{"from": t})
        else:
            types[k] = target
    casts, _ = plan(con, "__proposal", types)
    changes = [f"cast({quote(k)} as {v['to']}) as {quote(k)}" for k, v in casts.items()]
    changes.extend(f"timezone('UTC', {quote(k)}) as {quote(k)}" for k in utc)
    if not changes:
        return sql, {}
    return "select * replace (" + ", ".join(changes) + ") from (\n" + sql + "\n) src", {**casts, **utc}


def preserved(con, casts):
    before = schema(con, "__original")
    after = schema(con, "__proposal")
    fields = []
    for k, t in before.items():
        if after.get(k) != casts.get(k, {}).get("to", t):
            return False
        field = quote(k)
        if k in casts:
            field = (
                f"timezone('UTC', {field})"
                if t == "TIMESTAMP WITH TIME ZONE"
                else f"cast({field} as {t})"
            )
        fields.append(field)
    a = "select * from __original"
    b = "select " + ", ".join(fields) + " from __proposal"
    return not con.execute(
        f"select exists((({a}) except all ({b})) union all (({b}) except all ({a})))"
    ).fetchone()[0]


def transform(db, sql, contract, extend=True, types=True):
    report = dict(accepted=False, added=[], casts={}, reason="unchanged")
    try:
        with duckdb.connect(
            str(db),
            read_only=True,
            config={
                "threads": 1,
                "enable_external_access": False,
                "autoinstall_known_extensions": False,
                "autoload_known_extensions": False,
                "memory_limit": "512MB",
            },
        ) as con:
            timer = Timer(12, con.interrupt)
            timer.start()
            try:
                stmt = body(sql)
                execute(con, stmt)
                old = set(violations(con, contract))
                con.execute("alter table temp.main.__proposal rename to __original")
                new, added = expand(stmt, contract) if extend else (stmt, [])
                execute(con, new)
                new, casts = typed(con, new, contract) if types else (new, {})
                if not casts and not added:
                    return sql, report
                if casts:
                    con.execute("drop table temp.main.__proposal")
                    execute(con, new)
                if (
                    len(new) > 39500
                    or not preserved(con, casts)
                    or not set(violations(con, contract)) <= old
                ):
                    return sql, dict(report, reason="verification_failed")
                return new, dict(accepted=True, added=added, casts=casts, reason="verified")
            finally:
                timer.cancel()
                timer.join()
    except (duckdb.Error, ValueError, sqlglot.errors.SqlglotError) as exc:
        return sql, dict(report, reason=type(exc).__name__)

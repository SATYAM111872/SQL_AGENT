"""Check generated SELECTs locally before spending another model request or running dbt."""

from threading import Timer
import re
import duckdb

from ..execution import validate_sql
from ..planning.types import CONFIG, SCALAR, plan, rewrite
from ..repository import quote


def body(sql):
    stmt = CONFIG.sub("", sql, count=1).strip().removesuffix(";")
    if "{{" in stmt or "{%" in stmt:
        raise ValueError("Expected physical inputs")
    validate_sql(stmt)
    return stmt


def execute(con, sql):
    stmt = body(sql)
    parts = con.extract_statements(stmt)
    if len(parts) != 1 or parts[0].type != duckdb.StatementType.SELECT:
        raise ValueError("Only queries are allowed")
    con.execute("create temp table __proposal as\n" + stmt + "\n")


def violations(con, contract):
    actual = {f[0]: str(f[1]) for f in con.execute("select * from __proposal limit 0").description}
    fields = contract["interface"]["fields"]
    result = []
    for k in fields:
        if k not in actual:
            result.append("missing " + k)
            continue
        rule = contract["published"].get(k, {})
        typ = rule.get("type")
        if typ and typ != actual[k]:
            result.append("type " + k + " expected " + typ + " got " + actual[k])
        tests = rule.get("tests", {})
        field = quote(k)
        if (
            tests.get("not_null")
            and con.execute(f"select 1 from __proposal where {field} is null limit 1").fetchone()
        ):
            result.append("null " + k)
        if (
            tests.get("unique")
            and con.execute(
                f"select 1 from __proposal where {field} is not null group by {field} having count(*)>1 limit 1"
            ).fetchone()
        ):
            result.append("duplicate " + k)
        domain = tests.get("accepted_values")
        if domain:
            args = [str(v).lower() if isinstance(v, bool) else str(v) for v in domain]
            placeholders = ",".join("?" for _ in args)
            if con.execute(
                f"select 1 from __proposal where cast({field} as varchar) not in ({placeholders}) limit 1",
                args,
            ).fetchone():
                result.append("domain " + k)
    if contract.get("roles") and contract["interface"]["projection"] == "partial":
        for key, role in contract["roles"].items():
            prefix = role["alias_prefix"] + "_"
            if not any(col.startswith(prefix) and col != key for col in actual):
                result.append("no descriptive fields from " + role["dimension"] + " for role " + key)
    if contract["interface"]["projection"] == "exact":
        result.extend("extra " + k for k in sorted(actual.keys() - set(fields)))
    for key in contract["keys"]:
        grain = key.get("unique_together")
        if grain and set(grain) <= actual.keys():
            if con.execute(
                "select 1 from __proposal group by "
                + ", ".join(map(quote, grain))
                + " having count(*)>1 limit 1"
            ).fetchone():
                result.append("duplicate combination " + ",".join(grain))
    return result


def check(db, sql, contract, timeout=12):
    initial = sql
    outcome = dict(ok=False, issues=[], casts=[], aliases=[])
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
            timer = Timer(timeout, con.interrupt)
            timer.start()
            try:
                execute(con, sql)
                fields = contract["interface"]["fields"]
                actual = [r[0] for r in con.execute("select * from __proposal limit 0").description]
                rename = {
                    k: f for f in fields for k in actual if f != k and f.casefold() == k.casefold()
                }
                if rename and len({x.casefold() for x in fields}) == len(fields):
                    sql = (
                        "select "
                        + ", ".join(quote(k) + " as " + quote(rename.get(k, k)) for k in actual)
                        + " from (\n"
                        + body(sql)
                        + "\n) src"
                    )
                    con.execute("drop table temp.main.__proposal")
                    execute(con, sql)
                    outcome["aliases"] = sorted(rename.values())
                types = {
                    k: v["type"]
                    for k, v in contract["published"].items()
                    if v.get("type") and SCALAR.fullmatch(v["type"])
                }
                casts, _ = plan(con, "__proposal", types)
                if casts:
                    sql = rewrite(sql, casts)
                    con.execute("drop table temp.main.__proposal")
                    execute(con, sql)
                    outcome["casts"] = sorted(casts)
                outcome.update(ok=True, issues=violations(con, contract))
            finally:
                timer.cancel()
                timer.join()
    except (duckdb.Error, ValueError) as error:
        # Never send DuckDB errors containing physical row values.
        outcome["issues"] = [type(error).__name__]
        if isinstance(error, duckdb.BinderException):
            field = re.search(r'(?i)(?:referenced column|column named) "([a-z0-9_]+)"', str(error))
            if field:
                outcome["issues"].append("unknown column " + field[1])
        return initial, outcome
    return sql, outcome


def better(old, new):
    return new["ok"] and (not old["ok"] or set(new["issues"]) < set(old["issues"]))

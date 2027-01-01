"""Recover public interface requirements without opening a target model body."""

import re
from collections import defaultdict
from pathlib import Path

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.scope import traverse_scope

from ..contracts import rules
from ..grounding import SECRET
from ..repository import SAFE, document, inside, read

REF = re.compile(r"""{{-?\s*ref\(\s*['"]([\w-]+)['"]\s*\)\s*-?}}""")
SKIP = {
    "target",
    "dbt_packages",
    "logs",
    "gold",
    "evaluation_suite",
    "compiled",
    "snapshots",
    "reference",
    "expected",
}


def fields(sql, target):
    """Attribute only direct or unambiguous single-source columns. Do not evaluate Jinja."""
    sql = re.sub(r"{#.*?#}|{{\s*config\(.*?\)\s*}}", "", sql, flags=re.S)
    if target not in REF.findall(sql):
        return set()
    sql = REF.sub(lambda m: '"' + m[1] + '"', sql)
    sql = re.sub(r"{{\s*dbt\.type_\w+\(\)\s*}}", "VARCHAR", sql)
    sql = re.sub(r"{{\s*(?:dbt\.)?\w+\([^{}]*\)\s*}}", "NULL", sql)
    if "{%" in sql or "{{" in sql:
        return set()
    used = set()
    passthrough = set()
    try:
        queries = sqlglot.parse(sql, read="duckdb")
        if len(queries) != 1 or not isinstance(queries[0], exp.Query):
            return set()
        for scope in traverse_scope(queries[0]):
            sources = scope.selected_sources
            aliases = {
                alias.casefold()
                for alias, (_, src) in sources.items()
                if (isinstance(src, exp.Table) and not src.db and src.name == target)
                or id(src) in passthrough
            }
            if not aliases:
                continue
            single = len(sources) == 1
            node = scope.expression
            if not isinstance(node, exp.Select):
                continue
            if single and len(node.expressions) == 1 and node.expressions[0].sql() == "*":
                parent = node.parent
                if not (parent and parent.args.get("alias") and parent.args["alias"].columns):
                    passthrough.add(id(scope))
            for c in scope.columns:
                if c.table.casefold() in aliases or (not c.table and single):
                    used.add(c.name)
            if len(sources) == 2:
                for join in node.args.get("joins", []):
                    used.update(i.name for i in join.args.get("using") or [])
    except (sqlglot.errors.SqlglotError, RecursionError):
        return set()
    return {k for k in used if SAFE.fullmatch(k) and not SECRET.search(k)}


def paths(root, folder):
    for path in sorted(inside(root, root / folder).rglob("*")):
        if any(part in SKIP or part.startswith(".") for part in path.relative_to(root).parts):
            continue
        if path.is_file() and path.suffix in {".sql", ".yml", ".yaml"}:
            yield inside(root, path)


def collect(root, target):
    if not SAFE.fullmatch(target):
        raise ValueError("Invalid target")
    consumers = defaultdict(list)
    declared = {}
    enforced = False
    found = False
    root = Path(root).resolve()
    for folder in ("models", "tests"):
        for path in paths(root, folder):
            if path.suffix == ".sql":
                if path.stem.casefold() == target.casefold():
                    continue
                for field in sorted(fields(read(path), target)):
                    consumers[field].append(path.relative_to(root).as_posix())
                continue
            if folder != "models":
                continue
            for model in document(path).get("models") or []:
                if model.get("name") != target:
                    continue
                if found:
                    raise ValueError("Duplicate model declaration")
                found = True
                enforced = ((model.get("config") or {}).get("contract") or {}).get("enforced") is True
                for col in model.get("columns") or []:
                    key = col["name"]
                    tests = {}
                    for kind, opts in rules(col.get("data_tests") or col.get("tests")):
                        if not isinstance(opts, dict) or opts.get("where") or opts.get("config"):
                            continue
                        if kind in ("unique", "not_null"):
                            tests[kind] = True
                        if kind == "accepted_values":
                            values = opts.get("values")
                            if (
                                isinstance(values, list)
                                and 0 < len(values) <= 32
                                and all(type(x) in (bool, int, str) for x in values)
                            ):
                                tests[kind] = values
                    typ = col.get("data_type")
                    if typ:
                        try:
                            typ = str(duckdb.sqltype(str(typ)))
                        except duckdb.Error:
                            typ = None
                    declared[key] = dict(type=typ, tests=tests)
    return dict(target=target, enforced=enforced, declared=declared, consumers=dict(consumers))

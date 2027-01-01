import difflib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import sqlglot
from pydantic import BaseModel, ConfigDict, Field
from sqlglot import exp

from .dependencies import assert_acyclic, resolve
from .repository import SAFE, connect, inside, quote, read
from .templates import template_sql


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str
    sql: str = Field(min_length=1, max_length=40000)


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    plan: str = Field(min_length=1, max_length=2200)
    files: list[Edit] = Field(min_length=1, max_length=12)


def validate_sql(sql, repo=None):
    plain, refs, used_vars = template_sql(sql, repo)
    if any(x in plain for x in ("{{", "{%", "{#", "}}", "\x00")) or re.search(
        r"(?i)\b(read_\w+|write_\w+|\w+_scan|glob|query|query_table|getenv|current_setting|duckdb_\w+|load_extension|pragma_\w+)\s*\(|\b(from|join)\s*['\"]",
        plain,
    ):
        raise ValueError("unsafe_sql: unsupported external access or template syntax")
    try:
        stmts = [
            s for s in sqlglot.parse(plain, read="duckdb") if s and not isinstance(s, exp.Semicolon)
        ]
    except sqlglot.errors.SqlglotError as exc:
        raise ValueError("syntax: " + str(exc)[:400]) from None
    if (
        len(stmts) != 1
        or not isinstance(stmts[0], exp.Query)
        or any(isinstance(n, (exp.DDL, exp.DML, exp.Command, exp.Into)) for n in stmts[0].walk())
    ):
        raise ValueError("unsafe_sql: one SELECT required")
    return refs, used_vars


def patch(root, proposal, repo):
    staged = {}
    changed = 0
    names = {Path(e.path).stem for e in proposal.files}
    if len({n.casefold() for n in names}) != len(proposal.files):
        raise ValueError("duplicate_model")
    local = set(repo["models"]) | names
    edges = dict(repo["upstream"])
    for edit in proposal.files:
        if not re.fullmatch(r"models/(?:[\w-]+/)*[\w-]+\.sql", edit.path, re.ASCII):
            raise ValueError("unsafe_path")
        path = inside(root, root / edit.path)
        if (
            path in staged
            or path.is_reserved()
            or any(
                inside(root, p).is_symlink()
                for p in path.parents
                if p.is_relative_to(root) and p != root
            )
        ):
            raise ValueError("unsafe_path")
        if path.stem in repo["models"] and repo["models"][path.stem]["path"] != edit.path:
            raise ValueError(f"duplicate_model: edit {repo['models'][path.stem]['path']}")
        if edit.path.casefold().startswith("models/_agent_inputs/") or path.stem.casefold() in {
            n.casefold() for n in repo["input_bindings"] + repo["seeds"]
        }:
            raise ValueError("unsafe_path")
        refs, used_vars = validate_sql(edit.sql, repo)
        from .dependencies import PARSER, nodes

        for call in PARSER.parse(edit.sql).find_all(nodes.Call):
            if isinstance(call.node, nodes.Name) and call.node.name == "config":
                for kw in call.kwargs:
                    if (
                        kw.key == "alias"
                        and kw.value.value != path.stem
                        or kw.key == "schema"
                        and kw.value.value != "main"
                    ):
                        raise ValueError("unsafe_sql: cannot redirect output")
        dependencies = {resolve(k, args, repo, local) for k, args in sorted(refs)}
        for key in used_vars:
            for kind, args in repo["var_calls"][key]:
                dependencies.add(resolve(kind, args, repo, local))
        edges[path.stem] = sorted(dependencies)
        old = read(path) if path.exists() else ""
        new = edit.sql.strip() + "\n"
        changed += sum(
            1
            for line in difflib.ndiff(old.splitlines(), new.splitlines())
            if line.startswith(("+ ", "- "))
        )
        staged[path] = new
    assert_acyclic(edges, names)
    if not changed:
        raise ValueError("no_progress")
    for path, new in staged.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(new, encoding="utf8")
    return changed


def environment():
    env = {
        k: v
        for k, v in os.environ.items()
        if k.upper()
        in {
            "SYSTEMROOT",
            "WINDIR",
            "TEMP",
            "TMP",
            "PATH",
            "LANG",
            "LOCALAPPDATA",
            "SYSTEMDRIVE",
            "COMSPEC",
        }
    }
    env.update(
        DBT_SEND_ANONYMOUS_USAGE_STATS="false",
        DBT_USE_COLORS="false",
        PYTHONUTF8="1",
        DO_NOT_TRACK="1",
        OPENBLAS_NUM_THREADS="1",
    )
    return env


def dbt(root, commands, models, timeout):
    if (
        not commands
        or not set(commands) <= {"parse", "compile", "build", "run", "test"}
        or not all(SAFE.fullmatch(n) for n in models)
    ):
        raise ValueError("unsafe_command")
    args = [
        sys.executable,
        "-I",
        str(Path(__file__).with_name("worker.py").resolve()),
        ",".join(commands),
        *models,
    ]
    start = time.monotonic()
    try:
        r = subprocess.run(
            args,
            cwd=root,
            env=environment(),
            timeout=timeout,
            capture_output=True,
            encoding="utf8",
            errors="replace",
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return [
            dict(
                command=commands[0],
                code=124,
                stdout="",
                stderr="timeout",
                duration=time.monotonic() - start,
                nodes={},
            )
        ]
    rows = []
    for line in r.stdout.splitlines():
        if line.startswith("DBT_EVENT "):
            rows.append(json.loads(line[10:]))
    if not rows or (r.returncode and not rows[-1]["code"]):
        rows.append(
            dict(
                command=commands[min(len(rows), len(commands) - 1)],
                code=r.returncode or 1,
                stdout=r.stdout[-1800:],
                stderr=r.stderr[-1800:],
                duration=time.monotonic() - start,
                nodes={},
            )
        )
    return rows


def classify(error):
    for kind, pat in [
        ("timeout", "timeout|timed out"),
        ("unsafe", "unsafe_"),
        ("no_progress", "no_progress"),
        (
            "incorrect_ref",
            "incorrect_ref|depends on a node|depends on a source|was not found in the graph",
        ),
        ("syntax", "syntax|parser error"),
        ("ambiguous_column", "ambiguous"),
        (
            "missing_column",
            "column .*not found|does not have a column|referenced column|column .*does not exist",
        ),
        ("missing_table", "table .*does not exist|relation .*does not exist|schema .*does not exist"),
        ("aggregation", "group by|aggregate function"),
        ("type", "conversion error|cast|type mismatch|no function matches"),
        ("test", "failure in test|test failure"),
        ("compile", "compilation|parsing error|compile error"),
        ("semantic", "semantic"),
        ("invalid_patch", "validation error|duplicate_model"),
    ]:
        if re.search(pat, error, re.I):
            return kind
    return "runtime"


def verify(db, root, names, repo, objective):
    issues = []
    with connect(db) as con:
        for n in names:
            docs = repo["declarations"].get(n, {})
            rel = con.execute(
                "select table_schema,table_name from information_schema.tables where lower(table_name)=lower(?)",
                [n],
            ).fetchone()
            if not rel:
                continue
            table = ".".join(map(quote, rel))
            cols = {r[0].lower() for r in con.execute(f"select * from {table} limit 0").description}
            missing = [c for c in docs.get("columns", []) if c.lower() not in cols]
            if missing:
                issues.append(f"{n} missing declared columns {missing[:30]}")
            for col, tests in docs.get("tests", {}).items():
                if "unique" in tests and col.lower() in cols:
                    key = quote(col)
                    if con.execute(
                        f"select 1 from {table} where {key} is not null group by {key} having count(*)>1 limit 1"
                    ).fetchone():
                        issues.append(f"{n} duplicates at grain {col}")
            sql = read(root / repo["models"][n]["path"]).lower()
            for pattern, need in [
                (r"\bonly\b", r"\b(where|having|filter|qualify|case)\b"),
                (r"\brolling\b", r"\bover\s*\("),
                (r"\bmonthly\b", r"\b(month|month_id|month_start|date_trunc)\b"),
            ]:
                if re.search(pattern, objective.lower()) and not re.search(need, sql):
                    issues.append(f"{n} check requested {pattern} transformation, possibly upstream")
    return issues

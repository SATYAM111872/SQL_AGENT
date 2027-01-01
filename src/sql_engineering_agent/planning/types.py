"""Admit a declared cast only after checking the generated output on this input snapshot."""

import re
import shutil
import tempfile
import time
from pathlib import Path

import duckdb

from ..agent import load, save, solve
from ..execution import Proposal, Edit, validate_sql
from ..repository import quote, connect, project_root
from ..review.evidence import collect

SCALAR = re.compile(
    r"(?:U?(?:TINYINT|SMALLINT|INTEGER|BIGINT|HUGEINT)|FLOAT|DOUBLE|BOOLEAN|DATE|TIMESTAMP(?:_NS|_S|_MS)?|VARCHAR|DECIMAL\(\d+,\d+\))"
)
CONFIG = re.compile(
    r"""^\s*{{\s*config\s*\(\s*materialized\s*=\s*['"](?:table|view)['"]\s*\)\s*}}""", re.I
)


def declared_types(project, name):
    return {
        k: v["type"]
        for k, v in collect(project_root(project.resolve()), name)["declared"].items()
        if v["type"] and SCALAR.fullmatch(v["type"])
    }


def plan(con, name, expected):
    table = "main." + quote(name)
    actual = {c[0]: str(c[1]) for c in con.execute("select * from " + table + " limit 0").description}
    casts = {}
    skipped = {}
    for k, target in expected.items():
        typ = actual.get(k)
        if not typ or typ == target:
            continue
        if not SCALAR.fullmatch(typ) or not SCALAR.fullmatch(target):
            skipped[k] = "unsupported"
            continue
        col = quote(k)
        # Require a value to test. Equality includes null placement, overflow and precision loss.
        try:
            nonempty, changed = con.execute(f"""select count({col}), count(*) filter (where
                 try_cast(try_cast({col} as {target}) as {typ}) is distinct from {col}) from {table}""").fetchone()
        except duckdb.Error:
            skipped[k] = "unsupported"
            continue
        if not nonempty or changed:
            skipped[k] = "no_values" if not nonempty else "not_reversible"
        else:
            casts[k] = {"from": typ, "to": target}
    return casts, skipped


def rewrite(sql, casts):
    if not casts or any(not SCALAR.fullmatch(v["to"]) for v in casts.values()):
        raise ValueError("Invalid cast plan")
    match = CONFIG.match(sql)
    prefix = match.group() if match else ""
    body = sql[len(prefix) :].strip().removesuffix(";")
    if "{{" in body or "{%" in body:
        raise ValueError("Requires a physical input query")
    validate_sql(body)
    changes = ", ".join(f"cast({quote(k)} as {v['to']}) as {quote(k)}" for k, v in casts.items())
    revised = f"{prefix}\nselect * replace ({changes}) from (\n{body}\n) as proposed"
    validate_sql(revised)
    return revised


def preserved(before, after, name, casts):
    """Verify *all* rows after a dbt rebuild, with multiplicities and original types."""
    with tempfile.TemporaryDirectory() as tmp:
        files = []
        for folder, path in (("old", before), ("new", after)):
            local = Path(tmp) / folder / "inputs.duckdb"
            local.parent.mkdir()
            shutil.copyfile(path, local)
            files.append(local)
        with duckdb.connect() as c:
            for alias, path in zip(("original", "revised"), files, strict=True):
                c.execute(
                    "attach '"
                    + path.resolve().as_posix().replace("'", "''")
                    + "' as "
                    + alias
                    + " (read_only)"
                )
            c.execute("set enable_external_access=false")
            table = "main." + quote(name)

            def columns(alias):
                return {
                    x[0]: str(x[1])
                    for x in c.execute(f"select * from {alias}.{table} limit 0").description
                }

            left = columns("original")
            if columns("revised") != {k: casts[k]["to"] if k in casts else t for k, t in left.items()}:
                return False
            select = ", ".join(
                f"cast({quote(k)} as {t})" if k in casts else quote(k) for k, t in left.items()
            )
            a = f"select * from original.{table}"
            b = f"select {select} from revised.{table}"
            return not c.execute(
                f"select exists((({a}) except all ({b})) union all (({b}) except all ({a})))"
            ).fetchone()[0]


class Replay:
    def __init__(self, cfg, edit):
        self.cfg = cfg
        self.edit = edit

    def ask(self, task, prompt, kind, schema, trace, deadline):
        if kind != "generate":
            raise ValueError("No model repair allowed")
        trace("typed_replay")
        return Proposal(plan="Apply reversible declared casts", files=[self.edit]).model_dump_json()


def apply(project, task, name, original, dest, cfg, first=False):
    start = time.monotonic()
    state = load(original / "checkpoint.json")
    index = 0 if first else state["best"]
    row = state["history"][index] if 0 <= index < len(state["history"]) else {}
    prior = original / ("first.duckdb" if first else "prediction.duckdb")
    path = f"models/{name}.sql"
    result = dict(
        casts={}, skipped={}, accepted=False, declared=declared_types(project, name), reason="unchanged"
    )
    dest.mkdir(parents=True, exist_ok=False)
    chosen = (
        load(original / ("candidate-0.json" if first else "prediction.json"))
        if row.get("changed_files")
        else {}
    )
    if (
        result["declared"]
        and list(chosen) == [path]
        and any(
            step["command"] == "run"
            and not step["code"]
            and step["nodes"].get("model.reconstruct." + name) == "success"
            for step in row["steps"]
        )
    ):
        try:
            with tempfile.TemporaryDirectory(dir=dest) as td:
                local = Path(td) / "inputs.duckdb"
                shutil.copyfile(prior, local)
                with connect(local) as con:
                    result["casts"], result["skipped"] = plan(con, name, result["declared"])
            if result["casts"]:
                sql = rewrite(chosen[path], result["casts"])
                candidate = dest / "candidate"
                new = solve(
                    "typed",
                    name,
                    load(task / "objective.json"),
                    task / "project",
                    task / "inputs.duckdb",
                    candidate,
                    "v6",
                    Replay(cfg, Edit(path=path, sql=sql)),
                )
                if new["status"] == "passed" and preserved(
                    prior, candidate / "prediction.duckdb", name, result["casts"]
                ):
                    chosen = load(candidate / "prediction.json")
                    result.update(accepted=True, reason="verified")
                else:
                    result["reason"] = "verification_failed"
        except (duckdb.Error, ValueError) as error:
            result["reason"] = type(error).__name__
    result["seconds"] = time.monotonic() - start
    save(dest / "selected.json", chosen)
    save(dest / "decision.json", result)
    return result

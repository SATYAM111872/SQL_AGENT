"""Validate a generated relation against authored requirements using aggregate checks."""

import shutil
import tempfile
from pathlib import Path

import duckdb

from ..repository import connect, quote


def inspect_prediction(database, evidence):
    name = evidence["target"]
    columns = {}
    issues = []
    if not database.is_file():
        return ["missing_output"]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "inputs.duckdb"
        shutil.copyfile(database, path)
        with connect(path) as db:
            source = "main." + quote(name)
            try:
                columns = {
                    f[0]: str(f[1]) for f in db.execute(f"select * from {source} limit 0").description
                }
            except duckdb.CatalogException:
                return ["missing_output"]
            for k in sorted(set(evidence["declared"]) | set(evidence["consumers"])):
                if k not in columns:
                    issues.append("missing " + k)
                    continue
                rule = evidence["declared"].get(k)
                if not rule:
                    continue
                if rule["type"] and rule["type"] != columns[k]:
                    issues.append(f"type {k} expected {rule['type']} got {columns[k]}")
                field = quote(k)
                checks = rule["tests"]
                if (
                    checks.get("not_null")
                    and db.execute(f"select 1 from {source} where {field} is null limit 1").fetchone()
                ):
                    issues.append("null " + k)
                if (
                    checks.get("unique")
                    and db.execute(
                        f"select 1 from {source} where {field} is not null group by {field} having count(*)>1 limit 1"
                    ).fetchone()
                ):
                    issues.append("duplicate " + k)
                values = checks.get("accepted_values")
                if values:
                    args = [str(v).lower() if isinstance(v, bool) else str(v) for v in values]
                    placeholders = ",".join(["?"] * len(args))
                    if db.execute(
                        f"select 1 from {source} where cast({field} as varchar) not in ({placeholders}) limit 1",
                        args,
                    ).fetchone():
                        issues.append("invalid domain " + k)
            if evidence["enforced"]:
                issues.extend("extra " + k for k in sorted(columns.keys() - evidence["declared"].keys()))
    return issues

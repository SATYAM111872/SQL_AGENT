"""Development-only evaluation of a naive integer-width heuristic. Never edit a prediction."""

import sys
import shutil
import tempfile
from collections import Counter
from pathlib import Path

import duckdb

from planning_trial import cases, paths
from score_grounded import project
from score_planning import OUT
import score_public
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.planning.types import plan
from sql_engineering_agent.repository import quote

FILE = OUT / "dev_narrowing.json"


def narrow(db, name, protected):
    """Simulate an output projection. Do not consult reference metadata in the rule."""
    with duckdb.connect(str(db), config={"enable_external_access": False}) as c:
        relation = "main." + quote(name)
        proposal = {
            x[0]: "INTEGER"
            for x in c.execute("select * from " + relation + " limit 0").description
            if str(x[1]) == "BIGINT" and x[0] not in protected
        }
        wanted, _ = plan(c, name, proposal)
        if wanted:
            change = ", ".join(f"cast({quote(k)} as integer) as {quote(k)}" for k in wanted)
            # Snapshot views and tables alike, only in the disposable database.
            c.execute(f"create temp table width_test as select * replace ({change}) from {relation}")
            is_view = c.execute(
                "select 1 from duckdb_views() where schema_name='main' and view_name=?", [name]
            ).fetchone()
            kind = "view" if is_view else "table"
            c.execute(f"alter {kind} {relation} rename to width_test_original")
            c.execute(f"create table {relation} as select * from width_test")
    return list(wanted)


def measure():
    report = load(OUT / "dev.json")
    data = Counter()
    for (label, e, root, source), row in zip(cases("dev"), report["cases"], strict=True):
        name = e["name"]
        before = row["D"]
        if not before["ran"]:
            continue
        base, dest, _ = paths(label, root, name, "planned")
        audit = load(dest / "decision.json")
        chosen = dest / "candidate" if audit["accepted"] else base
        with tempfile.TemporaryDirectory(dir=root) as d, project(root, source.parent):
            tmp = Path(d)
            db = tmp / "inputs.duckdb"
            shutil.copyfile(chosen / "prediction.duckdb", db)
            changed = narrow(db, name, audit["declared"])
            if not changed:
                continue
            reference = score_public.materialize(e, tmp)
            with duckdb.connect(
                str(reference), read_only=True, config={"enable_external_access": False}
            ) as c:
                expected = {
                    x[0]: str(x[1])
                    for x in c.execute("select * from main." + quote(name) + " limit 0").description
                }
            after = score_public.compare(reference, db, name)
            gain = sum(expected.get(k) == "INTEGER" for k in changed)
            loss = sum(expected.get(k) == "BIGINT" for k in changed)
            if after["covered"] - before["covered"] != gain - loss:
                raise ValueError("Coverage drift")
            data.update(
                models=1,
                narrowed=len(changed),
                fields_fixed=gain,
                fields_broken=loss,
                tasks_fixed=int(after["strict"] and not before["strict"]),
                tasks_broken=int(before["strict"] and not after["strict"]),
            )
    return dict(data)


if __name__ == "__main__":
    if sys.argv[1:] == ["dev"]:
        result = measure()
        print(result)
        save(FILE, result)
    else:
        raise SystemExit("Development only. Use dev.")

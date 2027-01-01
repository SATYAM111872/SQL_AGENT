"""Score completed public model runs. Recompute references against the exact staged inputs."""

import hashlib
import shutil
import tempfile
from pathlib import Path
import duckdb
import yaml
from dbt.adapters.duckdb.column import DuckDBColumn

from public_models import ROOT, LOCK, DATA, policy, render
from score_analytics import ensure_closed, summary
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import records
from sql_engineering_agent.provider import configuration
from sql_engineering_agent.repository import quote


def reference_sql(code, variables):
    # dbt default__type_numeric requests precision 28 and scale 6.
    numeric = DuckDBColumn.numeric_type("numeric", 28, 6)
    return render(code.replace("{{ dbt.type_numeric() }}", numeric), variables)


def materialize(e, temp):
    name = e["name"]
    base = DATA / e["repo"].split("/")[1]
    conf = yaml.safe_load(next(base.rglob("dbt_project.yml")).read_text(encoding="utf8"))
    code = (base / e["path"]).read_text(encoding="utf8")
    sql, deps = reference_sql(code, conf.get("vars", {}))
    if deps != e["deps"] or name in deps:
        raise ValueError("Dependencies changed")
    db = temp / "ref.duckdb"
    shutil.copyfile(ROOT / "tasks" / name / "inputs.duckdb", db)
    with duckdb.connect(str(db), config={"enable_external_access": False, "threads": 1}) as con:
        if sorted(r[0] for r in con.execute("show tables").fetchall()) != deps:
            raise ValueError("Unexpected staged inputs")
        statements = con.extract_statements(sql)
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise ValueError("Unexpected statement")
        con.execute(f"create table {quote(name)} as {sql}")
    return db


def compare(expected, actual, name):
    target = quote(name)
    with duckdb.connect(config={"autoload_known_extensions": False, "threads": 2}) as c:
        for alias, path in [("gold", expected), ("inputs", actual)]:
            if path is not None:
                c.execute(
                    "attach '"
                    + path.resolve().as_posix().replace("'", "''")
                    + "' as "
                    + alias
                    + " (read_only)"
                )
        c.execute("set enable_external_access=false")

        def columns(alias):
            return {
                x[0]: str(x[1])
                for x in c.execute(f"select * from {alias}.main.{target} limit 0").description
            }

        right = columns("gold")
        rows = c.execute(f"select count(*) from gold.main.{target}").fetchone()[0]
        if not right or not rows:
            raise ValueError("Empty reference")
        left = columns("inputs") if actual else {}
        strict = False
        if left == right:
            fields = ", ".join(map(quote, right))
            a, b = [f"select {fields} from {side}.main.{target}" for side in ("inputs", "gold")]
            strict = not c.execute(
                f"select exists((({a}) except all ({b})) union all (({b}) except all ({a})))"
            ).fetchone()[0]
        return dict(
            reference_rows=rows,
            expected=len(right),
            covered=len(right.items() & left.items()),
            missing=len(right.keys() - left.keys()),
            extra=len(left.keys() - right.keys()),
            wrong_types=sum(left[k] != right[k] for k in left.keys() & right.keys()),
            exact_schema=left == right,
            strict=strict,
        )


def measure(e, track="predictions"):
    name = e["name"]
    folder = ROOT / track / name
    state = load(folder / "checkpoint.json")
    row = state["history"][state["best"]] if state["best"] >= 0 else {}
    trace = list(records(folder / "trace.jsonl"))

    def success(command):
        return any(
            s["command"] == command
            and s["code"] == 0
            and s["nodes"].get("model.reconstruct." + name) == "success"
            for s in row.get("steps", [])
        )

    ran = success("run")
    changed = row.get("changed_files", [])
    with tempfile.TemporaryDirectory(dir=ROOT) as d:
        temp = Path(d)
        ref = materialize(e, temp)
        actual = None
        if ran and changed == [f"models/{name}.sql"]:
            actual = temp / "inputs.duckdb"
            shutil.copyfile(folder / "prediction.duckdb", actual)
        result = compare(ref, actual, name)
        original = ROOT / e["repo"].split("/")[1] / "reference.duckdb"
        baseline = compare(original, actual, name)
        if "dbt.type_numeric()" not in (DATA / e["repo"].split("/")[1] / e["path"]).read_text(
            encoding="utf8"
        ):
            if not compare(original, ref, name)["strict"]:
                raise ValueError("Reference drift: " + name)
    return dict(
        task=name,
        repo=e["repo"],
        compiled=success("compile"),
        ran=ran,
        changed_files=changed,
        checks=state["status"] == "passed",
        reason=state["reason"],
        first_strict=result["strict"] if track == "predictions" else False,
        original_reference_strict=baseline["strict"],
        repaired=len(state["history"]) > 1,
        seconds=state["duration"],
        tokens=sum(
            t.get("input", 0) + t.get("output", 0) for t in trace if t["event"] == "model_completed"
        ),
        requests=sum(t["event"] == "model_requested" for t in trace),
        usd=sum(t.get("cost", 0) for t in trace),
        **result,
    )


def score(retry=False):
    lock = load(LOCK)
    if lock["policy"] != policy(configuration()[0]):
        raise ValueError("Release changed")
    for path, sha in lock["inputs"].items():
        if hashlib.sha256(Path(path).read_bytes()).hexdigest() != sha:
            raise ValueError("Source changed")
    entries = lock["cases"]
    ensure_closed(ROOT / "predictions", [(None, e["name"], None, None) for e in entries])
    if retry:
        from public_retry import failed_runs

        entries = list(failed_runs(entries))
        ensure_closed(ROOT / "retry", [(None, e["name"], None, None) for e in entries])
        for e in entries:
            name = e["name"]
            if load(ROOT / "predictions" / name / "candidate-0.json") != load(
                ROOT / "retry" / name / "candidate-0.json"
            ):
                raise ValueError("Replay changed")
    cases = [measure(e, "retry" if retry else "predictions") for e in entries]
    report = summary(cases)
    report.update(
        {
            k: sum(c[k] for c in cases)
            for k in ["missing", "extra", "wrong_types", "original_reference_strict"]
        }
    )
    out = Path("reports/public_models")
    out.mkdir(exist_ok=True, parents=True)
    save(out / ("retry.json" if retry else "results.json"), dict(summary=report, cases=cases))
    print(report)


if __name__ == "__main__":
    import sys

    score("--retry" in sys.argv)

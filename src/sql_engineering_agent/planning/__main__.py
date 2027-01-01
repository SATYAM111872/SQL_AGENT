"""Preview public output requirements or generate one model from selected DuckDB tables."""

import argparse
import json
from pathlib import Path

import duckdb
import yaml

from ..agent import load, save
from ..contracts import validate_outputs
from ..provider import configuration, Gemini, Ledger
from ..repository import document, project_root, quote, SAFE
from ..review.checks import inspect_prediction
from ..review.evidence import collect, paths
from .generate import generate, requirements
from .types import apply, declared_types


def documentation(root, name):
    """Allow only descriptions and field names into the synthetic dbt project."""
    for p in paths(root, "models"):
        if p.suffix not in (".yaml", ".yml"):
            continue
        for m in document(p).get("models") or []:
            if m.get("name") == name:
                fields = [
                    dict(name=c["name"], description=str(c.get("description") or ""))
                    for c in m.get("columns") or []
                ]
                return dict(name=name, description=str(m.get("description") or ""), columns=fields)
    raise ValueError("Declare the target in a models YAML file")


def stage(task, database, inputs, doc, objective):
    name = doc["name"]
    names = {x.casefold() for x in inputs}
    if (
        not names
        or len(names) != len(inputs)
        or name.casefold() in names
        or not all(SAFE.fullmatch(i) for i in inputs)
    ):
        raise ValueError("Specify distinct physical inputs excluding the target")
    if not database.is_file() or database.suffix != ".duckdb":
        raise ValueError("Provide an existing DuckDB file")
    folder = task / "project"
    (folder / "models").mkdir(parents=True)
    with duckdb.connect(str(task / "inputs.duckdb"), config={"autoload_known_extensions": False}) as db:
        db.execute(
            "attach '" + database.resolve().as_posix().replace("'", "''") + "' as upstream (read_only)"
        )
        db.execute("set enable_external_access=false")
        available = {
            r[0]
            for r in db.execute(
                "select table_name from duckdb_tables() where database_name='upstream' and schema_name='main'"
            ).fetchall()
        }
        if not set(inputs) <= available:
            raise ValueError("Every input must name an existing main table")
        for table in inputs:
            ident = quote(table)
            db.execute(f"create table main.{ident} as select * from upstream.main.{ident}")
    (folder / "dbt_project.yml").write_text(
        "name: reconstruct\nversion: '1.0'\nconfig-version: 2\n", encoding="utf8"
    )
    (folder / "models/schema.yml").write_text(
        yaml.safe_dump(dict(version=2, models=[doc])), encoding="utf8"
    )
    save(
        task / "objective.json",
        f"Build only models/{name}.sql as a dbt table in DuckDB. "
        f"Query the physical inputs {inputs} directly as main.<table> without ref/source. {objective}",
    )


def execute(project, name, task, output, client):
    base = output / "proposal"
    state = generate(project, task, name, base, client, "plan-" + output.name)
    if state["status"] == "paused":
        return dict(status="paused", reason=state["reason"])
    typed = output / "typed"
    audit = apply(project, task, name, base, typed, client.cfg)
    selected = load(typed / "selected.json")
    chosen = typed / "candidate" if audit["accepted"] else base
    evidence = collect(project, name)
    info = load(base / "requirements.json")
    for field in info["conflicts"]:
        evidence["consumers"].pop(field, None)
    database = chosen / "prediction.duckdb"
    issues = inspect_prediction(database, evidence)
    executed = state["status"] == "passed" or state["reason"] == "contract"
    if executed:
        # Recheck the selected output with the projection actually given to the generator.
        contract = load(base / "contract.json")
        spec = contract["outputs"][name]
        if info["additional"] and spec.get("projection_mode") != "minimum":
            spec["projection_mode"] = "partial"
        steps = load(chosen / "checkpoint.json")["history"][0]["steps"]
        issues.extend(validate_outputs(database, contract, steps, "reconstruct"))
    if list(selected) != [f"models/{name}.sql"]:
        issues.append("Expected a single target file")
    valid = executed and not issues
    report = dict(
        status="checks_passed" if valid else "needs_review",
        generation=state["reason"],
        issues=issues,
        types=audit,
    )
    save(output / "checks.json", report)
    save(output / "selected.json", selected)
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--objective", default="")
    parser.add_argument(
        "--generate", action="store_true", help="Allow one hosted proposal and local dbt execution"
    )
    parser.add_argument("--database", type=Path, help="Trusted DuckDB input database")
    parser.add_argument(
        "--input", action="append", help="One physical table in main, repeat for each dependency"
    )
    parser.add_argument("--output", type=Path, help="New private run folder outside the source project")
    args = parser.parse_args(argv)
    root = project_root(args.project.resolve())
    name = args.model
    info = requirements(root, name, args.objective)
    doc = documentation(root, name)
    if not args.generate:
        print(
            json.dumps(
                dict(documentation=doc, requirements=info, types=declared_types(root, name)), indent=2
            )
        )
        return
    if not args.database or not args.input or not args.output or not args.objective.strip():
        parser.error("Generation requires --database, --input, --objective and --output")
    out = args.output.resolve()
    if out.exists() or out.is_relative_to(root):
        parser.error("Use a new output directory outside your dbt project")
    cfg, key = configuration()
    if not key:
        parser.error("Generation needs a configured Gemini key")
    task = out / "task"
    objective = args.objective
    if info["enforced"]:
        objective += " Return only documented columns. The published dbt contract is enforced."
    stage(task, args.database, args.input, doc, objective)
    result = execute(root, name, task, out, Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg)))
    print(json.dumps(result, indent=2))
    if result["status"] != "checks_passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()

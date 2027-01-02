"""Preview public output requirements or generate one model from selected DuckDB tables."""

import argparse
import json
import tempfile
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


def interface_run(output, contract, client, revise, expand=False, standardize=False):
    from ..interface.runner import choose, draft, run_dbt

    run = "interface-" + output.name
    sql = draft(client, [contract], output / "request", run)[0]
    chosen = choose(client, output, contract, sql, run, allow_repair=revise)
    selection = load(output / "selection.json")
    evidence = selection["revision"] if selection["accepted"] else selection["first"]
    if expand or standardize:
        from ..semantics.shape import transform

        chosen, change = transform(output / "task/inputs.duckdb", chosen, contract, expand, standardize)
        selection["conventions"] = change
        save(output / "conventions.json", change)
    execution = run_dbt(output, contract, chosen, client.cfg)
    state = load(output / "initial/checkpoint.json")
    issues = list(evidence["issues"])
    if not execution["ran"] or state["status"] != "passed":
        issues.append(execution["error"] or state["reason"])
    valid = evidence["ok"] and not issues and not execution["missing"] and not execution["extra"]
    checks = dict(
        status="checks_passed" if valid else "needs_review",
        issues=issues,
        execution=execution,
        **selection,
    )
    prediction = output / "initial/prediction.json"
    save(output / "selected.json", load(prediction) if prediction.is_file() else {})
    save(output / "checks.json", checks)
    return checks


def profiled_run(args, root, doc, output, client):
    from ..contextual import runner

    name = doc["name"]
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        source = Path(tmp) / "source"
        stage(source, args.database, args.input, doc, args.objective)
        contract = runner.stage(source, root, name, output / "task")
    if args.interface:
        from ..interface.evidence import build

        contract = build(root, contract)
    if client is None:
        return contract
    save(output / "contract.json", contract)
    if args.interface:
        return interface_run(
            output, contract, client, args.revise, args.expand_fields, args.staging_types
        )
    sql = runner.request(client, [contract], output / "request", "profile-" + output.name)[0]
    before = runner.execute(output / "task", contract, sql, output / "initial", client.cfg)
    fix = None
    if args.revise and (not before["ran"] or before["extra"] or before["missing"]):
        repair = dict(**contract, prior_sql=sql, problem=before)
        fix = runner.request(client, [repair], output / "repair", "profile-" + output.name, True)[0]
    if args.review_types:
        from ..semantics.policy import review

        revision = (
            runner.execute(output / "task", contract, fix, output / "revision", client.cfg)
            if fix
            else None
        )
        accepted = revision is not None and runner.improve(before, revision)
        base = output / ("revision" if accepted else "initial")
        audit = review(root, output / "task", name, base, output / "types", client.cfg)
        save(output / "selected.json", load(output / "types/selected.json"))
        result = dict(
            before=before,
            revised=revision,
            accepted=accepted,
            typed=audit["accepted"],
            conflicts=audit["conflicts"],
            inferred=audit["inferred"],
        )
    else:
        result = runner.finish(root, output, contract, client.cfg, fix)
    chosen = output / ("revision" if result["accepted"] else "initial")
    if result["typed"]:
        chosen = output / "types/candidate"
    if args.money_types:
        from ..semantics.currency import apply_money

        currency = apply_money(
            root, output / "task", name, args.currency_example, chosen, output / "currency", client.cfg
        )
        result["currency"] = currency
        if currency["accepted"]:
            chosen = output / "currency/candidate"
            save(output / "selected.json", load(output / "currency/selected.json"))
    info = collect(root, name)
    info["enforced"] = contract["projection"] == "exact"
    info["consumers"] = {k: [] for k in contract["required_by_consumers"]}
    issues = inspect_prediction(chosen / "prediction.duckdb", info)
    state = load(chosen / "checkpoint.json")
    valid = state["status"] == "passed" and not issues
    checks = dict(status="checks_passed" if valid else "needs_review", issues=issues, **result)
    save(output / "checks.json", checks)
    return checks


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--objective", default="")
    parser.add_argument(
        "--profile", action="store_true", help="Include aggregate evidence from the selected inputs"
    )
    parser.add_argument(
        "--interface",
        action="store_true",
        help="Profile inputs, plan field mappings and check proposed SQL before dbt",
    )
    parser.add_argument(
        "--expand-fields",
        action="store_true",
        help="Carry through additional attributes on simple, open projections. Review for sensitive data.",
    )
    parser.add_argument(
        "--staging-types",
        action="store_true",
        help="Apply reversible staging conventions including UTC timestamps and compact integer measures",
    )
    parser.add_argument(
        "--revise",
        action="store_true",
        help="Allow one additional proposal for execution or field errors in profile mode",
    )
    parser.add_argument(
        "--generate", action="store_true", help="Allow one hosted proposal and local dbt execution"
    )
    parser.add_argument("--database", type=Path, help="Trusted DuckDB input database")
    parser.add_argument(
        "--input", action="append", help="One physical table in main, repeat for each dependency"
    )
    parser.add_argument("--output", type=Path, help="New private run folder outside the source project")
    parser.add_argument(
        "--review-types",
        action="store_true",
        help="Preserve integer widths and check staging types against project declarations",
    )
    parser.add_argument(
        "--money-types",
        action="store_true",
        help="Check monetary decimal precision from inputs or named local examples",
    )
    parser.add_argument(
        "--currency-example",
        action="append",
        default=[],
        help="Existing model with relevant DECIMAL casts, repeat as needed",
    )
    args = parser.parse_args(argv)
    if (args.expand_fields or args.staging_types) and not (args.interface and args.generate):
        parser.error("--expand-fields and --staging-types require --interface and --generate")
    if args.interface:
        if args.review_types or args.money_types:
            parser.error(
                "--interface handles declared types separately from --review-types and --money-types"
            )
        args.profile = True
    if args.currency_example and not args.money_types:
        parser.error("--currency-example requires --money-types")
    if args.money_types and not args.model.startswith("stg_"):
        parser.error("--money-types applies only to stg_ models")
    if args.money_types and not (args.profile and args.generate):
        parser.error("--money-types requires --profile and --generate")
    if args.review_types and not (args.generate and args.profile):
        parser.error("--review-types requires --profile and --generate")
    root = project_root(args.project.resolve())
    name = args.model
    info = requirements(root, name, args.objective)
    doc = documentation(root, name)
    if args.revise and not (args.profile and args.generate):
        parser.error("--revise requires --profile and --generate")
    if args.profile and not (args.database and args.input):
        parser.error("Profiling requires --database and --input")
    if args.profile and not args.generate:
        with tempfile.TemporaryDirectory() as tmp:
            preview = profiled_run(args, root, doc, Path(tmp) / "preview", None)
        print(json.dumps(preview, indent=2))
        return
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
    if args.currency_example:
        from ..semantics.currency import example_types

        example_types(root, name, args.currency_example)
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    if args.profile:
        result = profiled_run(args, root, doc, out, client)
    else:
        stage(task, args.database, args.input, doc, objective)
        result = execute(root, name, task, out, client)
    print(json.dumps(result, indent=2))
    if result["status"] != "checks_passed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()

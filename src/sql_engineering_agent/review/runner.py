"""Review a previously generated single-model SQL proposal against public project evidence."""

import time
import yaml

from ..agent import load, save, solve
from ..repository import SAFE, project_root
from .checks import inspect_prediction
from .evidence import collect


class Feedback:
    def __init__(self, client, interface, issues, current):
        self.cfg = client.cfg
        self.client = client
        self.interface = interface
        self.issues = issues
        self.current = current

    def ask(self, task, prompt, kind, schema, trace, deadline):
        if kind != "generate":
            raise ValueError("Expected single repair")
        context = prompt["context"]
        # A documented subset is a lower bound. Do not keep the original exact-list instruction.
        context.pop("output_contract", None)
        context["requirements"] = (
            "Fix the observed issues in the previous SQL, preserving other correct transformations. "
            "Return the complete corrected file at its existing path. "
            "The public dbt declarations and fields read by consumers are required output aliases. "
            "Unless enforced, these are a minimum, not a complete list. "
            "Rename source fields instead of keeping redundant copies. Distinguish derived fields from renames. "
            "Preserve grain, input types and unmentioned business attributes. Use the task's project settings "
            "when computing derived values. Honor declared types, unique and not_null checks and accepted values. "
            "Avoid changing filters, joins, or values without a specific requirement. "
            "For an isolated type mismatch cast the final expression only. "
            "Keep the original query whenever possible and explain what was corrected."
        )
        prompt["feedback"] = dict(
            issues=self.issues, previous_sql=self.current, requirements=self.interface
        )
        trace("review_requested", issues=len(self.issues))
        return self.client.ask(task, prompt, "repair", schema, trace, deadline)


def review(project, original, db, dest, name, client=None, run_id="review"):
    """Check first, optionally generate a single candidate. Never write to the project."""
    started = time.monotonic()
    if not SAFE.fullmatch(name):
        raise ValueError("Invalid model name")
    contract = load(original / "contract.json")
    if set(contract["outputs"]) != {name}:
        raise ValueError("Review requires one named output")
    previous = load(original / "prediction.json")
    path = f"models/{name}.sql"
    if list(previous) != [path]:
        raise ValueError("Expected one top-level model")
    interface = collect(project_root(project.resolve()), name)
    output = contract["outputs"][name]
    for k, field in output["columns"].items():
        interface["declared"].setdefault(k, dict(type=field["type"], tests={}))
    if not interface["declared"]:
        raise ValueError("No documented interface")
    issues = inspect_prediction(original / "prediction.duckdb", interface)
    if issues == ["missing_output"]:
        state = load(original / "checkpoint.json")
        if state["best"] >= 0:
            detail = state["history"][state["best"]]["detail"]
            if "same number of result columns" in detail:
                issues.append("Set operation branches must return the same number and types of columns.")
    result = dict(
        model=name,
        issues=issues,
        interface=interface,
        attempted=False,
        accepted=False,
        decision="no_observed_violation" if not issues else "review_required",
    )
    chosen = previous
    dest.mkdir(parents=True, exist_ok=False)
    save(dest / "review.json", result)
    if issues and client is not None:
        from ..grounding import STRICT

        if STRICT.search(contract["request"]) and set(interface["consumers"]) - set(output["columns"]):
            result["decision"] = "check_explicit_scope"
        else:
            project_copy = dest / "project"
            (project_copy / "models").mkdir(parents=True)
            (project_copy / "dbt_project.yml").write_text(
                yaml.safe_dump({"name": "reconstruct", "version": "1.0", "config-version": 2}),
                encoding="utf8",
            )
            doc = dict(name=name, columns=[dict(name=k) for k in interface["declared"]])
            (project_copy / "models/schema.yml").write_text(
                yaml.safe_dump(dict(version=2, models=[doc])), encoding="utf8"
            )
            candidate = dest / "candidate"
            result["attempted"] = True
            state = solve(
                run_id,
                name,
                contract["request"],
                project_copy,
                db,
                candidate,
                "v6",
                Feedback(client, interface, issues, previous),
            )
            result["decision"] = "rejected"
            result["status"] = state["status"]
            if state["status"] == "passed":
                new = load(candidate / "prediction.json")
                remaining = inspect_prediction(candidate / "prediction.duckdb", interface)
                result["remaining"] = remaining
                if list(new) == [path] and new[path].strip() != previous[path].strip() and not remaining:
                    chosen = new
                    result.update(accepted=True, decision="accepted")
    result["seconds"] = time.monotonic() - started
    save(dest / "selected.json", chosen)
    save(dest / "review.json", result)
    return result

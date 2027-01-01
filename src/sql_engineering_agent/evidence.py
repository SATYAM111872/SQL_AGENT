"""Candidate evidence and post-inference attribution. Never used for planning."""

import filecmp
import re
from pathlib import Path

from .agent import load
from .dataset import EXAMPLES
from .repository import inside, read


def sql_changes(source, candidate):
    """Reconstruct the net diff for old checkpoints, not all attempted edits."""
    if not candidate.exists() or not source.is_dir():
        return None
    result = []
    for path, sql in load(candidate).items():
        if not re.fullmatch(r"models/(?:[\w-]+/)*[\w-]+\.sql", path, re.ASCII):
            return None
        old = inside(source, source / path)
        if not old.exists() or read(old).strip() != sql.strip():
            result.append(path)
    return sorted(result)


def outcome(row, cmd):
    for step in row.get("steps", []):
        if step["command"] == cmd and (cmd != "test" or step["nodes"] or step["code"]):
            return step["code"] == 0
    return None


def candidate_evidence(folder, task, row, score, checks, first=False):
    prefix = "first" if first else "prediction"
    change_file = folder / ("candidate-0.json" if first else "prediction.json")
    changed = row.get("changed_files")
    if changed is None:
        changed = sql_changes(EXAMPLES / task, change_file)
    prediction = folder / (prefix + ".duckdb")
    original = EXAMPLES / task / (task[:-3] + ".duckdb")
    identical = None
    if prediction.is_file() and original.is_file():
        identical = filecmp.cmp(original, prediction, shallow=False)
    project = row.get("project")
    if not project and changed:
        from .repository import document

        config = EXAMPLES / task / "dbt_project.yml"
        if config.is_file():
            project = document(config).get("name")
    executed = {
        node.split(".")[-1]
        for step in row.get("steps", [])
        if step["command"] == "run"
        for node, status in step["nodes"].items()
        if node.startswith("model.")
        and status == "success"
        and (not project or node.startswith(f"model.{project}."))
    }
    matching = [p for p in changed or [] if Path(p).stem in executed]
    control = folder / "control.json"
    baseline = load(control)["score"] if control.is_file() else score if identical else None
    tests = outcome(row, "test")
    eligible = (
        bool(matching)
        and checks
        and outcome(row, "compile") is True
        and outcome(row, "run") is True
        and tests is not False
        and identical is False
    )
    # An upstream pass with an unmeasured starting score is unconfirmed.
    confirmed = (
        None
        if score is None or (score == 1 and eligible and baseline is None)
        else bool(score == 1 and eligible and baseline == 0)
    )
    return dict(
        changed_files=changed,
        executed_changes=matching,
        identical_input=identical,
        original_score=baseline,
        confirmed_completion=confirmed,
        dbt_compile=outcome(row, "compile"),
        execution=outcome(row, "run"),
        tests=tests,
    )

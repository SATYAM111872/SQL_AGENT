"""Evaluation only. Quantify how many misses a type-only intervention could address."""

from collections import Counter
import json
from pathlib import Path
import shutil
import sys
import tempfile

import planning_trial as trial
import score_public
from score_grounded import project
from score_planning import OUT
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.planning.types import plan
from sql_engineering_agent.repository import connect, quote


def inspect(db, reference, name, declared):
    with connect(reference) as ref, connect(db) as pred:
        query = "select * from main." + quote(name) + " limit 0"

        def types(c):
            return {x[0]: str(x[1]) for x in c.execute(query).description}

        expected, observed = types(ref), types(pred)
        wrong = {k: v for k, v in expected.items() if k in observed and observed[k] != v}
        reversible, _ = plan(pred, name, wrong)
        return [(observed[k] + " to " + v, k in declared, k in reversible) for k, v in wrong.items()]


def diagnose(group):
    report = load(OUT / (group + ".json"))
    types = Counter()
    failures = Counter()
    evidence = Counter()
    for (label, e, root, source), case in zip(trial.cases(group), report["cases"], strict=True):
        score = case["D"]
        if (e["name"], e["repo"]) != (case["task"], case["repo"]):
            raise ValueError("Task mismatch")
        if score["strict"]:
            continue
        if not score["ran"]:
            reason = "execution"
        elif score["missing"] or score["extra"]:
            reason = "field_set"
        elif score["wrong_types"]:
            reason = "types_with_matching_names"
        else:
            reason = "rows_with_matching_schema"
        failures[reason] += 1
        if not score["wrong_types"]:
            continue
        folder, dest, _ = trial.paths(label, root, e["name"], "planned")
        audit = load(dest / "decision.json")
        chosen = dest / "candidate" if audit["accepted"] else folder
        with tempfile.TemporaryDirectory(dir=root) as d, project(root, source.parent):
            tmp = Path(d)
            ref = score_public.materialize(e, tmp)
            actual = tmp / "inputs.duckdb"
            shutil.copyfile(chosen / "prediction.duckdb", actual)
            diffs = inspect(actual, ref, e["name"], audit["declared"])
            if len(diffs) != score["wrong_types"]:
                raise ValueError("Type count drift")
            for pair, declared, safe in diffs:
                types[pair] += 1
                evidence["declared" if declared else "undeclared"] += 1
                evidence["reversible" if safe else "unsupported_or_lossy"] += 1
            if reason == "types_with_matching_names" and all(safe for _, _, safe in diffs):
                evidence["matching_names_all_reversible"] += 1
    return dict(failures=dict(failures), conversions=dict(types.most_common()), evidence=dict(evidence))


def check(data, report):
    rows = [c["D"] for c in report["cases"]]
    wrong = sum(r["wrong_types"] for r in rows)
    ev = Counter(data["evidence"])
    failures = Counter(data["failures"])
    if (
        sum(data["conversions"].values()) != wrong
        or ev["reversible"] + ev["unsupported_or_lossy"] != wrong
        or ev["declared"] + ev["undeclared"] != wrong
        or sum(failures.values()) != sum(not r["strict"] for r in rows)
        or failures["execution"] != sum(not r["ran"] for r in rows)
        or failures["field_set"] != sum(bool(r["ran"] and (r["missing"] or r["extra"])) for r in rows)
        or failures["rows_with_matching_schema"]
        != sum(r["exact_schema"] and not r["strict"] for r in rows)
        or ev["matching_names_all_reversible"] > failures["types_with_matching_names"]
    ):
        raise ValueError("Diagnosis drift")


if __name__ == "__main__":
    if sys.argv[1:] not in (["dev"], ["holdout"], ["--verify"]):
        raise SystemExit("Expected dev, holdout or --verify")
    for group in ("dev", "holdout"):
        path = OUT / (group + "_errors.json")
        if sys.argv[1:] == ["--verify"]:
            result = load(path)
        elif sys.argv[1:] == [group]:
            result = diagnose(group)
            save(path, result)
        else:
            continue
        check(result, load(OUT / (group + ".json")))
        print(group, json.dumps(result))

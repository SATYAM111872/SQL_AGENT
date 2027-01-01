"""Evaluate both single proposals and their verified type variants after inference closes."""

import shutil
import statistics
import sys
import tempfile
from pathlib import Path

import planning_trial as trial
import score_public
from check_freeze import digest
from score_grounded import paired, project
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import records
from sql_engineering_agent.provider import Config

OUT = Path("reports/planning")
COST = ("requests", "tokens", "usd", "seconds")
METRICS = (
    "compiled",
    "ran",
    "strict",
    "exact_schema",
    "covered",
    "expected",
    "missing",
    "extra",
    "wrong_types",
)
COMPARISONS = ("AB", "CD", "AC", "BD", "AD")


def grade(folder, first, tmp, name, expected):
    state = load(folder / "checkpoint.json")
    if state["status"] not in ("passed", "failed"):
        raise ValueError("Incomplete execution")
    row = state["history"][0] if state["history"] else {}
    if not first and len(state["history"]) > 1:
        raise ValueError("Unexpected additional proposal")

    def ok(command):
        return any(
            s["command"] == command
            and s["code"] == 0
            and s["nodes"].get("model.reconstruct." + name) == "success"
            for s in row.get("steps", [])
        )

    actual = None
    changed = row.get("changed_files", [])
    if ok("run") and changed == [f"models/{name}.sql"]:
        actual = tmp / "inputs.duckdb"
        shutil.copyfile(folder / ("first.duckdb" if first else "prediction.duckdb"), actual)
    return dict(
        ran=ok("run"),
        compiled=ok("compile"),
        changed_files=changed,
        **score_public.compare(expected, actual, name),
    )


def expense(folder, first):
    trace = [x for x in records(folder / "trace.jsonl") if x.get("kind") == "generate"]
    if first:
        seconds = load(folder / "checkpoint.json")["history"][0]["elapsed_seconds"]
    else:
        seconds = load(folder / "timing.json")["seconds"]
    completed = [t for t in trace if t["event"] == "model_completed" and not t.get("error")]
    if len(completed) > 1:
        raise ValueError("Multiple generations")
    return dict(
        requests=sum(t["event"] == "model_requested" for t in trace),
        tokens=sum(t["input"] + t["output"] for t in completed),
        usd=sum(t["cost"] for t in completed),
        seconds=seconds,
    )


def evaluate(label, e, root, context):
    name = e["name"]
    case = dict(repo=e["repo"], task=name)
    if label == "holdout":
        hashes = load(trial.cohort.LOCK)["inputs"][e["repo"]]
        if any(trial.cohort.sha((context / path).read_bytes()) != h for path, h in hashes.items()):
            raise ValueError("Reference changed")
    with tempfile.TemporaryDirectory(dir=root) as d, project(root, context.parent):
        tmp = Path(d)
        ref = score_public.materialize(e, tmp)
        for arm, src, out in zip(trial.ARMS, "AB", "CD", strict=True):
            folder, dest, first = trial.paths(label, root, name, arm)
            decision = load(dest / "decision.json")
            candidate = dest / "candidate"
            before = grade(folder, first, tmp, name, ref)
            cost = expense(folder, first)
            case[src] = {**before, **cost}
            after = before
            if decision["accepted"] != (decision["reason"] == "verified"):
                raise ValueError("Invalid type decision")
            if decision["accepted"]:
                if not decision["casts"] or load(candidate / "prediction.json") != load(
                    dest / "selected.json"
                ):
                    raise ValueError("Selection mismatch")
                after = grade(candidate, False, tmp, name, ref)
            elif before["changed_files"] and load(dest / "selected.json") != load(
                folder / ("candidate-0.json" if first else "prediction.json")
            ):
                raise ValueError("Original changed")
            case[out] = dict(
                **after,
                **cost,
                decision=decision["reason"],
                planned=len(decision["casts"]),
                skipped=len(decision["skipped"]),
                declared=len(decision["declared"]),
            )
            case[out]["seconds"] += decision["seconds"]
    evidence = load(root / "planned" / name / "requirements.json")
    case["evidence"] = {k: len(v) for k, v in evidence.items() if k != "enforced"}
    return case


def validate(c, name):
    if (
        c["covered"] + c["missing"] + c["wrong_types"] != c["expected"]
        or min(c[k] for k in METRICS + COST) < 0
    ):
        raise ValueError("Inconsistent counts")
    if c["exact_schema"] != (c["expected"] == c["covered"] and not c["extra"]):
        raise ValueError("Schema mismatch")
    if not c["ran"] and (c["covered"] or c["wrong_types"] or c["extra"]):
        raise ValueError("Field credit without execution")
    if c["strict"] and not (
        c["compiled"]
        and c["ran"]
        and c["exact_schema"]
        and c["changed_files"] == [f"models/{name}.sql"]
        and c["reference_rows"] > 0
    ):
        raise ValueError("Insufficient evidence")


def summarize(rows):
    n = len(rows)
    sums = {k: sum(c[k] for c in rows) for k in METRICS + COST}
    return dict(
        scheduled=n,
        attempted=sum(c["requests"] > 0 for c in rows),
        graded=n,
        changed=sum(bool(c["changed_files"]) for c in rows),
        upstream_credit=None,
        **sums,
        accuracy=sums["strict"] / n,
        coverage=sums["covered"] / sums["expected"],
        mean_seconds=sums["seconds"] / n,
        median_seconds=statistics.median(c["seconds"] for c in rows),
        mean_usd=sums["usd"] / n,
        cast_models=sum(c.get("decision") == "verified" for c in rows),
        cast_columns=sum(c["planned"] for c in rows if c.get("decision") == "verified"),
    )


def archived(rows):
    baseline = []
    for label in ("paired", "transfer"):
        name = label + ".json"
        pre = load(Path("reports/grounded") / name)["cases"]
        post = load(Path("reports/review") / name)["cases"]
        for a, b in zip(pre, post, strict=True):
            c = rows[len(baseline)]
            if (c["strict"], c["covered"], c["task"], c["repo"]) != (
                a["first_strict"],
                a["first_covered"],
                a["task"],
                a["repo"],
            ):
                raise ValueError("Baseline drift")
            baseline.append({**b, **{k: a[k] + b[k] for k in COST}})
    return baseline


def report(group, cases):
    keys = [(e["repo"], e["name"]) for _, e, _, _ in trial.cases(group)]
    if len(set(keys)) != len(keys) or keys != [(x["repo"], x["task"]) for x in cases]:
        raise ValueError("Unexpected cohort")
    arms = {k: [] for k in "ABCD"}
    for row in cases:
        for k in arms:
            validate(row[k], row["task"])
            arms[k].append(dict(repo=row["repo"], task=row["task"], **row[k]))
        for before, after in ("AC", "BD"):
            a, b = row[before], row[after]
            if any(a[k] != b[k] for k in COST[:-1]) or b["seconds"] < a["seconds"]:
                raise ValueError("Type step made additional calls")
            if b["decision"] == "verified" and not (
                0 < b["planned"] <= b["declared"]
                and a["ran"]
                and b["ran"]
                and all(a[k] == b[k] for k in ("extra", "missing", "changed_files"))
            ):
                raise ValueError("Type step changed projection")
            if b["decision"] != "verified" and any(a[k] != b[k] for k in METRICS + ("changed_files",)):
                raise ValueError("Unverified edit")
    pairs = list(COMPARISONS)
    if group == "dev":
        arms["R"] = archived(arms["A"])
        pairs.append("RD")
    summaries = {k: summarize(v) for k, v in arms.items()}
    comparisons = {a + b: paired(arms[a], arms[b]) for a, b in pairs}
    return dict(release=digest(trial.LOCK), summary=summaries, changes=comparisons, cases=cases)


def run(group, verify):
    trial.verify(Config(**load(trial.generation.LOCK)["config"]))
    path = OUT / (group + ".json")
    if verify:
        current = load(path)
        if current != report(group, current["cases"]):
            raise ValueError("Summary changed")
    else:
        todo = list(trial.cases(group))
        for label, e, root, _ in todo:
            for arm in trial.ARMS:
                _, dest, _ = trial.paths(label, root, e["name"], arm)
                if not (dest / "decision.json").is_file():
                    raise ValueError("Complete all pairs before grading")
        current = report(group, [evaluate(*case) for case in todo])
        OUT.mkdir(exist_ok=True)
        save(path, current)
    for k, v in current["summary"].items():
        print(
            group,
            k,
            *(
                f"{key}={v[key]}"
                for key in (
                    "strict",
                    "covered",
                    "wrong_types",
                    "requests",
                    "cast_models",
                    "mean_seconds",
                )
            ),
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        for label in ("dev", "holdout"):
            run(label, True)
    elif sys.argv[1:] in (["dev"], ["holdout"]):
        run(sys.argv[1], False)
    else:
        raise SystemExit("Expected dev, holdout or --verify")

"""Rebuild metrics from saved checkpoints and spans."""

import csv
import filecmp
import json
import re
from collections import Counter
from itertools import combinations
from math import comb
from statistics import mean, median, quantiles

from .agent import load, save
from .dataset import EXAMPLES, records
from .evaluation import run_path
from .evidence import candidate_evidence, outcome


def ratio(a, b):
    return a / b if b else None


def avg(xs):
    return mean(xs) if xs else None


def percentile(xs, n):
    return avg(xs) if len(xs) < 2 else quantiles(xs, n=100, method="inclusive")[n - 1]


def wilson(k, n):
    if not n:
        return None
    z = 1.96
    p = k / n
    center = (p + z * z / (2 * n)) / (1 + z * z / n)
    width = z * (p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5 / (1 + z * z / n)
    return [max(0, center - width), min(1, center + width)]


def unchanged(task, folder):
    """Compare bytes, not mtimes. Never read an expected database here."""
    if not re.fullmatch(r"[a-z0-9_]+[0-9]{3}", task):
        return None
    db = EXAMPLES / task / (task[:-3] + ".duckdb")
    prediction = folder / "prediction.duckdb"
    if not db.is_file() or not prediction.is_file():
        return None
    return filecmp.cmp(db, prediction, shallow=False)


def rows(run):
    root = run_path(run)
    meta = load(root / "run.json")
    result = []
    for i in meta["ids"]:
        path = root / i
        state = load(path / "checkpoint.json") if (path / "checkpoint.json").exists() else {}
        trace = records(path / "trace.jsonl") if (path / "trace.jsonl").exists() else []
        history = state.get("history", [])
        score = load(path / "score.json") if (path / "score.json").exists() else {}
        events = Counter(t["event"] for t in trace)
        calls = [t for t in trace if t["event"] == "model_completed"]
        tools = [t for t in trace if t.get("tool")]
        status = state.get("status", "pending")
        diagnosis = (
            load(path / "diagnostic.json").get("reason")
            if (path / "diagnostic.json").is_file()
            else None
        )
        reason = state.get("reason", "pending")
        if diagnosis == "unsafe_project":
            reason = diagnosis
        observed = score.get("score")
        idx = state.get("best", -1)
        best = history[idx] if history and idx >= 0 else {}

        evidence = candidate_evidence(path, i, best, observed, status == "passed")
        audit_path = path / "independent.json"
        prediction = path / "prediction.duckdb"
        independent = False if observed == 0 else None
        if observed == 1 and audit_path.is_file() and prediction.is_file():
            audit = load(audit_path)
            if (
                audit["prediction_mtime"] == prediction.stat().st_mtime_ns
                and audit["full_match"] is not None
                and audit["starting_match"] is not None
            ):
                independent = bool(
                    evidence["confirmed_completion"]
                    and audit["full_match"]
                    and not audit["starting_match"]
                )
        result.append(
            dict(
                run_id=run,
                task=i,
                repository=i[:-3],
                variant=meta["variant"],
                model=meta["model"],
                split=meta["split"],
                status=status,
                reason=reason,
                score=observed,
                independently_confirmed=independent,
                **evidence,
                scoring_error=score.get("error"),
                category="DBT" if meta["split"] not in ("fixture", "local") else meta["split"],
                schema_calls=events["schema_loaded"],
                schema_seconds=sum(t["duration"] for t in trace if t["event"] == "schema_loaded"),
                inspection_seconds=sum(
                    t["duration"] for t in trace if t["event"] == "repository_inspected"
                ),
                budget_fraction=ratio(events["model_requested"], meta["config"].get("daily")),
                sql_valid=next(
                    (not bool(t["error"]) for t in tools if t["event"] == "patch_applied"), None
                ),
                failure="semantic_or_output_mismatch"
                if observed == 0 and status == "passed"
                else reason
                if status != "passed"
                else None,
                checks=status == "passed",
                first_pass=bool(history and history[0].get("stage") == 5),
                first_compile=outcome(history[0], "compile") if history else None,
                repairs=events["repair_started"],
                recovered=bool(events["repair_started"] and status == "passed"),
                interventions=state.get("errors", []).count("semantic"),
                errors=state.get("errors", []),
                verified=events["verification_completed"],
                modified=len(state.get("modified", [])),
                lines=sum(r["lines"] for r in history),
                steps=len(trace),
                tools=len(tools),
                tool_errors=sum(bool(t["error"]) for t in tools),
                route=next((t["decision"] for t in trace if t["event"] == "routed"), None),
                calls=events["model_requested"],
                failed_requests=sum(bool(t["error"]) for t in calls),
                rate_limits=sum(t["error"] == "rate_limit" for t in calls),
                cache_hits=events["cache_hit"],
                retry_success=sum(t["attempt"] > 0 and not t["error"] for t in calls),
                retries=sum(t["attempt"] > 0 for t in calls),
                input=sum(t.get("input", 0) for t in calls),
                output=sum(t.get("output", 0) for t in calls),
                usd=sum(t.get("cost", 0) for t in calls),
                seconds=sum(t["duration"] for t in trace if t["event"] == "task_completed")
                or state.get("duration", 0),
                llm_seconds=sum(t["duration"] for t in calls),
                dbt_seconds=sum(t["duration"] for t in tools if "nodes" in t),
                tool_seconds=sum(t["duration"] for t in tools),
                retry_seconds=sum(t["duration"] for t in trace if t["event"] == "retry_wait"),
                score_seconds=score.get("duration"),
                context_estimate=next(
                    (t["estimated_tokens"] for t in trace if t["event"] == "context_ready"), None
                ),
                resumed=events["task_started"] > 1,
                patches=events["patch_applied"],
                rejected=sum(bool(t["error"]) for t in tools if t["event"] == "patch_applied"),
            )
        )
    return result


def summary(data):
    taken = [r for r in data if r["status"] not in ("pending", "unavailable")]
    done = [r for r in taken if r["status"] in ("passed", "failed", "crash")]
    scored = [r for r in taken if r["score"] is not None]
    n = len(scored)
    k = sum(r["score"] for r in scored)
    t = len(taken)
    times = [r["seconds"] for r in taken]

    def total(key):
        return sum(r[key] for r in taken)

    def rate(key):
        return avg([int(r[key]) for r in taken if r[key] is not None])

    def count(fn):
        return sum(bool(fn(r)) for r in taken)

    requests = total("calls")
    metrics = dict(
        scheduled=len(data),
        attempted=t,
        completed=len(done),
        scored=n,
        correct=k,
        incorrect=n - k,
        accuracy=ratio(k, n),
        independently_confirmed=sum(r.get("independently_confirmed") is True for r in scored)
        if n and all(r.get("independently_confirmed") is not None for r in scored)
        else None,
        confirmed=sum(r["confirmed_completion"] is True for r in scored),
        confirmed_per_attempt=ratio(sum(r["confirmed_completion"] is True for r in scored), t)
        if n
        else None,
        confirmed_tasks=[r["task"] for r in scored if r["confirmed_completion"] is True],
        attribution_pending=[
            r["task"] for r in scored if r["score"] and r["confirmed_completion"] is None
        ],
        credited_unchanged=[r["task"] for r in scored if r["score"] and r["identical_input"] is True],
        credited_changed=[r["task"] for r in scored if r["score"] and r["identical_input"] is False],
        credited_with_checks=sum(1 for r in scored if r["score"] and r["checks"]),
        interval95=wilson(k, n),
        completion=ratio(len(done), len(data)),
        crash_rate=ratio(count(lambda r: r["status"] == "crash"), t),
        check_pass=rate("checks"),
        first_static_patch=rate("sql_valid"),
        daily_budget_fraction=sum(r.get("budget_fraction") or 0 for r in taken),
        scored_coverage=ratio(n, len(data)),
        credited_per_attempt=ratio(k, t),
        mean_context_tokens=avg(
            [r["context_estimate"] for r in taken if r["context_estimate"] is not None]
        ),
        category={
            g: avg([r["score"] for r in scored if r["category"] == g])
            for g in sorted({r["category"] for r in data})
        },
        first_pass=rate("first_pass"),
        first_compile=rate("first_compile"),
        compile=rate("dbt_compile"),
        execution=rate("execution"),
        tests=rate("tests"),
        repair_recovery=ratio(total("recovered"), count(lambda r: r["repairs"])),
        early_stop=ratio(count(lambda r: r["first_pass"] or r["reason"] == "repeated_failure"), t),
        repeated=ratio(count(lambda r: r["reason"] == "repeated_failure"), t),
        timeout=ratio(count(lambda r: "timeout" in r["reason"]), t),
        budget_exhaustion=ratio(count(lambda r: "budget" in r["reason"]), t),
        invalid_patch=ratio(total("rejected"), total("patches")),
        unsafe_rejections=count(lambda r: "unsafe" in r["errors"]),
        tool_error_rate=ratio(total("tool_errors"), total("tools")),
        interventions=total("interventions"),
        recovery_after_verification=ratio(
            count(lambda r: r["interventions"] and r["checks"]), count(lambda r: r["interventions"])
        ),
        requests=requests,
        failed_requests=total("failed_requests"),
        rate_limits=total("rate_limits"),
        retry_success=ratio(total("retry_success"), total("retries")),
        cache_hit_rate=ratio(total("cache_hits"), total("cache_hits") + requests),
        input=total("input"),
        output=total("output"),
        tokens=total("input") + total("output"),
        estimated_usd=total("usd"),
        usd_per_correct=ratio(total("usd"), k),
        p90=percentile(times, 90),
        p95=percentile(times, 95),
        median=median(times) if times else None,
        maximum=max(times, default=None),
        routes=dict(Counter(r["route"] for r in taken if r["route"])),
        failures=dict(Counter(r["failure"] for r in data if r["failure"])),
        repository={
            g: avg([r["score"] for r in scored if r["repository"] == g])
            for g in sorted({r["repository"] for r in data})
        },
        resume_completion=ratio(sum(r["resumed"] for r in done), total("resumed")),
    )
    for key in (
        "steps",
        "modified",
        "lines",
        "tools",
        "repairs",
        "calls",
        "usd",
        "seconds",
        "schema_seconds",
        "schema_calls",
        "inspection_seconds",
        "tool_seconds",
        "llm_seconds",
        "dbt_seconds",
        "retry_seconds",
    ):
        metrics["mean_" + key] = ratio(total(key), t)
    for err in ("missing_column", "missing_table", "syntax", "type"):
        metrics[err + "_rate"] = ratio(count(lambda r: err in r["errors"]), t)
    return metrics


def paired(left, right, key="score"):
    a = {
        r["task"]: r[key]
        for r in left
        if r[key] is not None and r["status"] not in ("pending", "unavailable")
    }
    b = {
        r["task"]: r[key]
        for r in right
        if r[key] is not None and r["status"] not in ("pending", "unavailable")
    }
    ids = a.keys() & b.keys()
    fixed = sorted(i for i in ids if b[i] > a[i])
    broken = sorted(i for i in ids if a[i] > b[i])
    n = len(fixed) + len(broken)
    p = (
        min(1, 2 * sum(comb(n, j) for j in range(min(len(fixed), len(broken)) + 1)) / 2**n)
        if ids
        else None
    )
    return dict(
        n=len(ids),
        fixed=fixed,
        broken=broken,
        delta=ratio(len(fixed) - len(broken), len(ids)),
        exact_p=p,
    )


def fmt(x, scale=1):
    return f"{x * scale:.2f}" if x is not None else "N/A"


def report(runs, dest):
    dest.mkdir(parents=True, exist_ok=True)
    groups = {r: rows(r) for r in runs}
    meta = {r: load(run_path(r) / "run.json") for r in runs}
    summaries = {r: summary(g) for r, g in groups.items()}
    all_rows = [row for group in groups.values() for row in group]
    table = [
        "| Run | Version | Attempted / scheduled | Scored | Correct | Success % | Mean s | P95 s | Calls/task | USD est. |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    costs = [
        "# Usage",
        "",
        "Estimated USD from reported token counts. Failed calls without usage have unknown cost. No billing data.",
        "",
    ]
    latency = [
        "# Latency",
        "",
        "Mean wall time per attempted task in seconds, excluding scoring. Tool time includes dbt.",
        "",
    ]
    failures = [
        "# Failure analysis",
        "",
        "Local termination reasons and evaluator mismatches by run. A failed dbt test can coexist with a passing grader score.",
        "",
    ]
    experiments = []
    for r, m in summaries.items():
        v = meta[r]["variant"]
        table.append(
            f"| {r} | {v} | {m['attempted']} / {m['scheduled']} | {m['scored']} | {m['correct']} | {fmt(m['accuracy'], 100)} | {fmt(m['mean_seconds'])} | {fmt(m['p95'])} | {fmt(m['mean_calls'])} | {m['estimated_usd']:.6f} |"
        )
        costs.append(
            f"- {r} ({v}) used {m['requests']} requests, {m['input']} input and {m['output']} output tokens. Estimate USD {m['estimated_usd']:.6f}."
        )
        latency.append(
            f"- {r} ({v}) mean {fmt(m['mean_seconds'])}, median {fmt(m['median'])}, p90 {fmt(m['p90'])}, p95 {fmt(m['p95'])}, LLM {fmt(m['mean_llm_seconds'])}, dbt {fmt(m['mean_dbt_seconds'])}."
        )
        for k, count in m["failures"].items():
            examples = [row["task"] for row in groups[r] if row["failure"] == k]
            failures.append(
                f"- {r} ({v}) {k} in {count}/{m['scheduled']}, including {', '.join(examples[:3])}."
            )
        if m["credited_unchanged"]:
            failures.append(
                f"- {r} received credit for byte-identical starting databases on {', '.join(m['credited_unchanged'])}."
            )
        experiments.append({**meta[r], "metrics": m})
    for name, subset in [
        ("ablation_results", runs),
        ("baseline_results", [r for r in runs if meta[r]["variant"] == "v0"]),
    ]:
        if not subset:
            continue
        with (dest / (name + ".csv")).open("w", newline="", encoding="utf8") as f:
            w = csv.DictWriter(
                f, fieldnames=["run_id", "variant", "split", *summaries[subset[0]].keys()]
            )
            w.writeheader()
            for r in subset:
                w.writerow(
                    dict(
                        run_id=r,
                        variant=meta[r]["variant"],
                        split=meta[r]["split"],
                        **{
                            k: json.dumps(v) if isinstance(v, (dict, list)) else v
                            for k, v in summaries[r].items()
                        },
                    )
                )
    (dest / "task_results.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in all_rows), encoding="utf8"
    )
    comparisons = {}
    for a, b in combinations(runs, 2):
        if all(meta[a][key] == meta[b][key] for key in ("ids", "config", "revision", "assets", "demo")):
            comparisons[a + " to " + b] = {
                k: paired(groups[a], groups[b], k)
                for k in ("score", "checks", "confirmed_completion", "independently_confirmed")
            }
    save(dest / "paired.json", comparisons)
    save(dest / "experiments.json", experiments)
    final = [
        "# Evaluation results",
        "",
        "Accuracy uses scored tasks only. Local checks measure execution. Unavailable and unfinished tasks remain in task_results.jsonl. See experiments.json for 95% Wilson intervals, configuration and splits. Small, related samples limit generalization.",
        "",
        *table,
        "",
        "### Attribution check",
        "",
        "Execution attribution requires a changed SQL file that ran successfully, a changed database, passing local checks, a positive grader score and a zero starting-database score. Independent confirmation also requires a separate full-output comparison.",
        "",
        *[
            f"- {r} attributed {m['confirmed']}/{m['attempted']} attempts. Independent confirmations {m['independently_confirmed'] if m['independently_confirmed'] is not None else 'pending'}. Pending positive controls {len(m['attribution_pending'])}."
            for r, m in summaries.items()
            if m["scored"]
        ],
        "",
        *[
            f"- {r} had {m['credited_with_checks']} credits with passing local checks. Credits on unchanged inputs totalled {len(m['credited_unchanged'])}."
            for r, m in summaries.items()
        ],
        "",
        "Byte identity is checked whenever both database files are available. A byte change alone cannot establish a correct transformation.",
    ]
    for name, body in [
        ("final_report", final),
        ("failure_analysis", failures),
        ("cost_analysis", costs),
        ("latency_analysis", latency),
    ]:
        (dest / (name + ".md")).write_text("\n".join(body) + "\n", encoding="utf8")
    return "\n".join(final)

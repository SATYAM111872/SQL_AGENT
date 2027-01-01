"""Recreate the curated report from the original local run IDs. No model calls."""

import csv
import json
from pathlib import Path

from chart import chart

from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import records
from sql_engineering_agent.evaluation import run_path
from sql_engineering_agent.metrics import fmt, report, rows, summary

OUT = Path("reports")
SMOKE = "09e4bfbb7979"
HELD = "0aedbbe2b4cd"
DEV = load(Path("configs/frozen.json"))["selection_runs"]
HYPOTHESES = {
    "v0": "Can an instruction and model paths alone produce a correct output?",
    "v1": "Can declarations, metadata and SQL context reduce column mistakes?",
    "v2": "Can dbt feedback repair failed generations within three rounds?",
    "v3": "Will checks for column shape and grain improve evaluator credit?",
    "v4": "Will selective planning and verification improve the quality/cost tradeoff?",
}


def append(name, text):
    with (OUT / name).open("a", encoding="utf8") as out:
        out.write("\n" + text.strip() + "\n")


def build():
    selected = [SMOKE, *DEV, HELD]
    report(selected, OUT)
    # Exclude the smoke and held-out runs from the matched ablation CSV.
    ablation = OUT / "ablation_results.csv"
    with ablation.open(encoding="utf8") as f:
        records_csv = list(csv.DictReader(f))
    with ablation.open("w", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=records_csv[0].keys())
        w.writeheader()
        w.writerows(r for r in records_csv if r["run_id"] in DEV)
    registry = load(OUT / "experiments.json")
    for entry in registry:
        run = entry["run_id"]
        v = entry["variant"]
        entry["purpose"] = (
            "smoke" if run == SMOKE else "frozen holdout" if run == HELD else "development ablation"
        )
        entry["hypothesis"] = (
            HYPOTHESES[v]
            if run in DEV
            else (
                "Check the full pipeline"
                if run == SMOKE
                else "Estimate transfer of the frozen V1 policy"
            )
        )
        entry["baseline"] = DEV[DEV.index(run) - 1] if run in DEV[1:] else None
        entry["decision"] = (
            "default" if v == "v1" and run in DEV else ("optional" if run in DEV else "measurement only")
        )
    save(OUT / "experiments.json", registry)
    chart(OUT)

    test = rows(HELD)
    m = summary(test)
    missing = [r["task"] for r in test if r["status"] == "unavailable"]
    refused = [r["task"] for r in test if r["reason"] == "unsafe_project"]
    pending = [r["task"] for r in test if r["score"] is None and r["task"] not in missing + refused]
    totals = {
        k: sum(e["metrics"][k] for e in registry)
        for k in ("requests", "input", "output", "estimated_usd", "failed_requests", "rate_limits")
    }
    print(totals)
    note = f"""## Reading the results

All runs use Gemini 3.1 Flash-Lite, temperature zero and the pinned upstream evaluator with Harbor database files. The original Drive archives were download-limited. This is a partial reproduction on mirrored assets. No leaderboard claim is made.

- The first V2 row is a separate smoke test on analytics_engineering001. The next five rows share the same ordered four development IDs. The last row is the frozen held-out run.
- V1 fixed maturity001 versus V0 and broke no scored development task. The exact paired p-value was 1.00 on three pairs. V2–V4 did not add a correct task. V1 had the fewest calls among policies with 2/3. Only V1 was applied to the held-out split.
- The split scheduled 59 held-out tasks. {m["attempted"]} were attempted, {m["scored"]} graded and {m["correct"]} credited ({fmt(m["accuracy"], 100)}%, Wilson 95% interval {fmt(m["interval95"][0], 100)}%–{fmt(m["interval95"][1], 100)}%). Counting all attempts in the denominator gives {m["correct"]}/{m["attempted"]} or {fmt(m["credited_per_attempt"], 100)}%. Related tasks and incomplete coverage limit interpretation.
- {sum(r["checks"] for r in test)} of {m["attempted"]} passed local checks. {m["credited_with_checks"]} earned evaluator credit and passed locally. {len(m["credited_unchanged"])} credited files were byte-identical to the starting database. Starting-database controls attribute {m["confirmed"]} completions in {m["attempted"]} attempts. See the [follow-up audit](followup.md) for negative controls, structural replays and eight paired development results.
- The mirror lacked {", ".join(missing)}. Workspace policy rejected {", ".join(refused)} before generation. {("Unscored predictions include " + ", ".join(pending) + ".") if pending else "Every saved prediction received a score."}
- No held-out results informed original selection. These tasks now count as development data after diagnostic inspection. Repeated evaluation of development IDs, changing network and CPU load, provider nondeterminism and the very small development sample prevent strong causal claims.
"""
    append("final_report.md", note)
    append(
        "cost_analysis.md",
        f"""## Assumptions and budget

The [Gemini pricing page](https://ai.google.dev/gemini-api/docs/pricing) listed USD 0.25 per million input and USD 1.50 per million output tokens on 2026-12-31. These are standard text prices, without free credits or discounts. Thinking tokens are included in reported output.

The separate smoke, five development comparisons and frozen holdout used {totals["requests"]} requests, {totals["input"]:,} input and {totals["output"]:,} output tokens ({totals["input"] + totals["output"]:,} total). The estimate is USD {totals["estimated_usd"]:.7f}. There were {totals["failed_requests"]} failed requests and {totals["rate_limits"]} rate-limit responses. Local request utilization was {totals["requests"]}/400. One project budget was used. Other users' traffic and actual billed cost are unknown.

The smoke used four calls. A preflight scenario of 68 tasks × 5 variants × 2 calls would require 680 calls before retries, beyond the daily cap. Only a matched development slice and one frozen held-out policy were run. The scorer and scripted fixtures make no hosted calls. This original total excludes the [subsequent development comparison](followup.md).
""",
    )
    append(
        "latency_analysis.md",
        f"""## Interpretation

Wall times include request throttling and local execution, excluding the separate scoring process. The first evaluator pass on divvy001 timed out after 300 seconds. Rescoring the saved file with a 600-second timeout finished in 395 seconds without repeating inference. The held-out policy averaged {m["mean_inspection_seconds"]:.3f} s for repository inspection and {m["mean_schema_seconds"]:.3f} s for metadata per attempted task, including early exits. Downloads and other processes ran concurrently. The measurements are unsuitable for hardware-normalized comparisons. Local fixture tests ran on Windows 11 x64 with 12 logical CPUs and Python 3.12.1.""",
    )
    append(
        "failure_analysis.md",
        """## Controlled development comparisons

All three V0 attempts failed locally with missing columns. For example, lever001 referenced a key absent from the posting relation. Adding repository and schema context in V1 reduced terminal missing-column failures from three to one. The graded count increased from one to two. All three unchanged development databases scored zero in a separate control. A partially materialized dependency can earn credit even if a downstream model fails.

On analytics_engineering001 the model assumed a customer ID on the purchase orders source. The V2 experiment supplied binder and test errors. It progressed from a failing model to tests exposing duplicate grain and missing fields, but the grade stayed zero. V3 checked declared columns and uniqueness. The verifier flagged omitted columns on lever001, and three more requests eventually cleared local checks. Its initial and selected predictions both scored one. V4 combined routing and planning. It stopped on a repeated failure on the purchase-order task. Planning alone is not isolated by this comparison.

The offline replay in repair_audit.json rebuilt the first candidates of four repaired development cases and graded them separately. Zero cases gained credit and zero lost credit. Only one initially credited case was exposed to repairs. The sample cannot establish a safe regression rate. V1 remains the provisional default. Other variants remain optional.

## Held-out observations and future tests

The counts above reflect final local reasons, including failures that the upstream grader credited. Static rejection may reflect unsupported Jinja or non-query syntax. Invalid references can reflect package dependencies absent from literal ref discovery. Some projects were rejected before inference by the project-content policy. A successful execution with a zero score can also indicate wrong grain, filters, output relation or joins. No gold rows were examined to diagnose these cases.

The [latest development report](development.md) documents the subsequent paired study. The [follow-up audit](followup.md) measures revised dependency discovery, validation and staging against these historical failures. Its offline compile results leave the frozen scores unchanged.
""",
    )
    trace = records(run_path(SMOKE) / "analytics_engineering001/trace.jsonl")
    keys = {
        "event",
        "run_id",
        "task_id",
        "span",
        "at",
        "duration",
        "status",
        "error",
        "kind",
        "attempt",
        "input",
        "output",
        "cost",
        "round",
        "decision",
        "code",
    }
    (OUT / "sample_trace.jsonl").write_text(
        "".join(json.dumps({k: v for k, v in row.items() if k in keys}) + "\n" for row in trace),
        encoding="utf8",
    )


if __name__ == "__main__":
    build()

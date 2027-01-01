"""Post-inference comparison of the revised V6 run to the recorded V6 baseline."""

import argparse
from pathlib import Path

from contract_study import measure

from sql_engineering_agent.agent import load, save
from sql_engineering_agent.evaluation import run_path
from sql_engineering_agent.metrics import paired


def compare(run, dest):
    study = load(Path("reports/contracts/study.json"))
    baseline = next(r for r in study["runs"] if r["version"] == "v6")
    meta = load(run_path(run) / "run.json")
    if meta["variant"] != "v6" or meta.get("pipeline_revision") not in (
        "contract-lineage",
        "contract-lineage-bounded",
    ):
        raise ValueError("Expected a V6 lineage run")
    if meta["config"] != load(Path("configs/contract_release.json"))["config"]:
        raise ValueError("Model configuration changed")
    current = measure(run, "v6")
    if [c["task"] for c in current["cases"]] != [c["task"] for c in baseline["cases"]]:
        raise ValueError("Cohort drift")
    if current["totals"]["graded"] != baseline["totals"]["graded"]:
        raise ValueError("Score all available cases before comparison")

    def available(group):
        return [c for c in group["cases"] if c["status"] != "unavailable"]

    a, b = available(baseline), available(current)
    if [c["task"] for c in a] != [c["task"] for c in b]:
        raise ValueError("Available tasks changed")
    effects = {
        key: paired(a, b, key) for key in ("strict", "score", "checks", "exact_schema", "dbt_compile")
    }
    dest.mkdir(exist_ok=True, parents=True)
    save(
        dest / "spider.json",
        dict(split="development", baseline=baseline["run"], current=current, effects=effects),
    )
    print(effects)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("run")
    parser.add_argument("--out", type=Path, default=Path("reports/lineage"))
    args = parser.parse_args()
    compare(args.run, args.out)

"""Prepare a clean reproduction from the published lock without overwriting it."""

import argparse

import analytics
from sql_engineering_agent.agent import load
from sql_engineering_agent.provider import configuration


def prepare_inputs():
    cfg, _ = configuration()
    published = load(analytics.LOCK)
    if analytics.freeze(cfg) != published:
        raise ValueError("Match the published source and settings before preparing inputs")
    original = analytics.LOCK
    try:
        analytics.LOCK = analytics.ROOT / "replica_lock.json"
        analytics.prepare(cfg)
        if load(analytics.LOCK) != published:
            raise ValueError("Replica differs from published lock")
    finally:
        analytics.LOCK = original


def verify_reports():
    import score_analytics as scoring
    from check_freeze import digest

    for label in ("results", "faults"):
        report = load(scoring.REPORT / (label + ".json"))
        if report["reference_sha256"] != digest(scoring.REFERENCE):
            raise ValueError("Reference changed")
        tasks = list(analytics.tasks())
        if label == "faults":
            tasks = tasks[::3]
        cases = report["cases"]
        if [(c["project"], c["task"], c["expected"]) for c in cases] != [
            (project, name, len(cols)) for project, name, cols, _ in tasks
        ]:
            raise ValueError("Unexpected task list")
        for c in cases:
            if c["strict"] and not (
                c["ran"]
                and c["compiled"]
                and c["exact_schema"]
                and c["changed_files"] == ["models/" + c["task"] + ".sql"]
                and c["expected"] == c["covered"]
            ):
                raise ValueError("Missing completion evidence")
            if c["first_strict"] != c["strict"] and not c["repaired"]:
                raise ValueError("Unexplained candidate change")
        if report["summary"] != scoring.summary(cases):
            raise ValueError("Summary mismatch")
        print(label, report["summary"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "verify"])
    if parser.parse_args().action == "prepare":
        prepare_inputs()
    else:
        verify_reports()

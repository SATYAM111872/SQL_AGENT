"""Verify the release policy and exclude any inspected task from future holdout claims."""

import hashlib
import sys
from dataclasses import asdict
from pathlib import Path

from sql_engineering_agent.agent import load
from sql_engineering_agent.cli import DEFAULT
from sql_engineering_agent.provider import SYSTEM, Config


def digest(path):
    return hashlib.sha256(path.read_text(encoding="utf8").encode()).hexdigest()


def fingerprint():
    files = sorted(Path("src/sql_engineering_agent").glob("*.py")) + [
        Path("requirements.lock"),
        Path("scripts/independent_check.py"),
        Path("scripts/fresh_tasks.py"),
        Path("scripts/contract_study.py"),
        Path("scripts/compare_repair.py"),
        Path("scripts/compare_lineage.py"),
        Path("scripts/replay_reconstruction.py"),
    ]
    return {p.as_posix(): digest(p) for p in files}


def verify(ids=()):
    frozen = load(Path("configs/frozen_v3.json"))
    if frozen["variant"] != DEFAULT or DEFAULT != "v1" or frozen["repair_triggers"]:
        raise ValueError("Policy changed")
    if frozen["config"] != asdict(Config()):
        raise ValueError("Defaults changed")
    if frozen["system_sha256"] != hashlib.sha256(SYSTEM.encode()).hexdigest():
        raise ValueError("Prompt changed")
    release = Path("configs/grounded_release.json")
    active = load(release)
    if active["source_sha256"] != fingerprint():
        raise ValueError("Source changed")
    known = load(Path("configs/splits.json"))
    if set(frozen["development_ids"]) != set(known["dev"] + known["test"]):
        raise ValueError("Split changed")
    overlap = set(ids) & set(frozen["development_ids"])
    if overlap:
        raise ValueError("Already allocated to development: " + ", ".join(sorted(overlap)))


if __name__ == "__main__":
    verify(sys.argv[1:])
    print("V1 defaults, prompt and active release files verified.")

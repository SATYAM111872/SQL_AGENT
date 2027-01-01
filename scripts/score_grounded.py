"""Grading only, after inference closes. Reuse the original named multiset comparison."""

from contextlib import contextmanager
import hashlib
import zipfile
from pathlib import Path
import shutil
import sys
import tempfile

import public_models as dev
import transfer_study as external
import score_public as grader
from grounded_study import TRACK, FREEZE, release
from score_analytics import summary
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.provider import configuration

OUT = Path("reports/grounded")
BASE = Path("reports/public_models/results.json")


def key(case):
    return case["repo"] + "/" + case["task"]


def summarize(cases):
    result = summary(cases)
    for k in ("missing", "extra", "wrong_types", "first_covered", "first_ran", "partial", "format_hint"):
        result[k] = sum(c[k] for c in cases)
    return result


def paired(baseline, cases):
    if len(cases) != len(baseline) or [key(c) for c in baseline] != [key(c) for c in cases]:
        raise ValueError("Different cohorts")
    changes = {"fixed": [], "lost": [], "retained": [], "neither": []}
    for old, new in zip(baseline, cases, strict=True):
        if (old["expected"], old["reference_rows"]) != (new["expected"], new["reference_rows"]):
            raise ValueError("Reference changed")
        bucket = (
            ("retained" if old["strict"] else "fixed")
            if new["strict"]
            else ("lost" if old["strict"] else "neither")
        )
        changes[bucket].append(key(new))
    return changes


@contextmanager
def project(root, data):
    old = grader.ROOT, grader.DATA
    try:
        grader.ROOT, grader.DATA = root, data
        yield
    finally:
        grader.ROOT, grader.DATA = old


def measure(entry, folder):
    c = grader.measure(entry, TRACK)
    state = load(folder / "checkpoint.json")
    step = state["history"][0]
    name = entry["name"]
    ran = any(
        s["command"] == "run"
        and s["code"] == 0
        and s["nodes"].get("model.reconstruct." + name) == "success"
        for s in step["steps"]
    )
    valid = ran and step["changed_files"] == [f"models/{name}.sql"]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        actual = None
        if valid:
            actual = Path(tmp) / "inputs.duckdb"
            shutil.copyfile(folder / "first.duckdb", actual)
        ref = grader.materialize(entry, Path(tmp))
        first = grader.compare(ref, actual, name)
    hints = load(folder / "contract.json")["evidence"]
    c.update(
        first_ran=ran,
        first_strict=first["strict"],
        first_covered=first["covered"],
        trigger=step["error"] if c["repaired"] else None,
        partial=bool(hints["staging"]),
        format_hint=bool(hints["date_formats"]),
    )
    return c


def score(transfer):
    if release(configuration()[0]) != load(FREEZE):
        raise ValueError("Release changed")
    entries = external.verify() if transfer else load(dev.LOCK)["cases"]
    data = external.ROOT / "sources" if transfer else dev.DATA
    if not transfer:
        for path, sha in load(dev.LOCK)["inputs"].items():
            if hashlib.sha256(Path(path).read_bytes()).hexdigest() != sha:
                raise ValueError("Changed public input")
    else:
        for repo, files in load(external.LOCK)["inputs"].items():
            slug = repo.split("/")[1]
            with zipfile.ZipFile(external.DATA / (slug + ".zip")) as archive:
                if archive.comment.decode() != external.REVISIONS[repo]:
                    raise ValueError("Revision changed")
                prefix = archive.namelist()[0].split("/")[0] + "/"
                for path, sha in files.items():
                    source = archive.read(prefix + path)
                    if hashlib.sha256(source).hexdigest() != sha:
                        raise ValueError("Changed transfer archive")
                    if path.endswith(".sql"):
                        source = external.translate(source.decode("utf8")).encode()
                    if (data / slug / path).read_bytes() != source:
                        raise ValueError("Changed transfer input")
    queue = []
    for e in entries:
        root = external.ROOT / e["repo"].split("/")[1] if transfer else dev.ROOT
        folder = root / TRACK / e["name"]
        state = load(folder / "checkpoint.json")
        if (
            state["status"] not in {"passed", "failed"}
            or not state["history"]
            or state["variant"] != TRACK
        ):
            raise ValueError("Unfinished inference")
        queue.append((root, e, folder))
    cases = []
    for root, e, folder in queue:
        with project(root, data):
            cases.append(measure(e, folder))
    report = dict(summary=summarize(cases), cases=cases)
    if not transfer:
        report["changes"] = paired(load(BASE)["cases"], cases)
    OUT.mkdir(parents=True, exist_ok=True)
    save(OUT / ("transfer.json" if transfer else "paired.json"), report)
    print(report["summary"])
    if not transfer:
        print(report["changes"])


def verify(transfer):
    report = load(OUT / ("transfer.json" if transfer else "paired.json"))
    cases = report["cases"]
    entries = load(external.LOCK if transfer else dev.LOCK)["cases"]
    if [key(c) for c in cases] != [e["repo"] + "/" + e["name"] for e in entries]:
        raise ValueError("Inventory changed")
    for c in cases:
        if c["expected"] != c["missing"] + c["covered"] + c["wrong_types"]:
            raise ValueError("Column totals")
        if c["strict"] and not (
            c["exact_schema"]
            and c["ran"]
            and c["compiled"]
            and c["changed_files"] == ["models/" + c["task"] + ".sql"]
        ):
            raise ValueError("Completion evidence")
        if not c["repaired"] and c["strict"] != c["first_strict"]:
            raise ValueError("Candidate changed")
    if summarize(cases) != report["summary"]:
        raise ValueError("Summary mismatch")
    if not transfer and paired(load(BASE)["cases"], cases) != report["changes"]:
        raise ValueError("Comparison mismatch")
    print("Verified", len(cases), "tasks")


if __name__ == "__main__":
    if sys.argv[1:] == ["verify"]:
        verify(False)
        verify(True)
    elif sys.argv[1:] in (["transfer"], ["paired"]):
        score(sys.argv[1] == "transfer")
    else:
        raise SystemExit("Expected paired, transfer or verify")

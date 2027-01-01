"""Frozen external reconstruction study. Never pass reference schemas or results to inference."""

import argparse
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path

import duckdb
import yaml
from check_freeze import fingerprint
from contract_study import assess

from sql_engineering_agent.agent import load, now, save, solve
from sql_engineering_agent.dataset import records
from sql_engineering_agent.execution import dbt
from sql_engineering_agent.provider import Gemini, Ledger, configuration
from sql_engineering_agent.repository import connect, document, inspect_repo, workspace

COHORT = Path("configs/fresh_cohort.json")
FREEZE = Path("configs/contract_release.json")
ROOT = Path("runs/fresh_study")
SOURCE = Path("data/jaffle_pinned")
REPORT = Path("reports/contracts/fresh.json")


def release():
    study = load(Path("reports/contracts/study.json"))
    if FREEZE.exists():
        raise ValueError("Release already frozen")
    cfg, _ = configuration()
    save(
        FREEZE,
        dict(
            version=study["selected"],
            source_sha256=fingerprint(),
            config=asdict(cfg),
            cohort=load(COHORT),
            development=[r["run"] for r in study["runs"]],
        ),
    )


def verify():
    frozen = load(FREEZE)
    if frozen["source_sha256"] != fingerprint() or load(COHORT) != frozen["cohort"]:
        raise ValueError("Release changed")
    return frozen


def prepare():
    frozen = verify()
    git = ["git", "-c", "safe.directory=" + SOURCE.resolve().as_posix(), "-C", str(SOURCE)]
    rev = subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip()
    if rev != frozen["cohort"]["commit"] or subprocess.check_output(git + ["status", "--porcelain"]):
        raise ValueError("Require clean pinned checkout")
    build_inputs()


def build_inputs():
    ROOT.mkdir(parents=True, exist_ok=True)
    raw = ROOT / "inputs.duckdb"
    if raw.exists():
        raise ValueError("Already prepared")
    with duckdb.connect(str(raw)):
        pass
    ref = ROOT / "reference"
    built = workspace(SOURCE, ref, raw)
    # Only the trusted loader opens CSV files. Both dbt workers retain their external access restrictions.
    with duckdb.connect(str(built), config={"autoload_known_extensions": False}) as con:
        for seed in sorted((ref / "seeds").rglob("*.csv")):
            if not seed.stem.isidentifier() or not seed.resolve().is_relative_to(ref.resolve()):
                raise ValueError("Invalid seed")
            con.read_csv(str(seed.resolve()), header=True, sample_size=-1).create(seed.stem)
        if not con.execute("show tables").fetchall():
            raise ValueError("No CSV inputs")
    shutil.copyfile(built, raw)
    models = sorted((SOURCE / "models").rglob("*.sql"))
    result = dbt(ref, ["compile", "run", "test"], [p.stem for p in models], 180)
    if len(result) != 3 or any(step["code"] for step in result):
        raise RuntimeError(str(result[-1])[:600])
    index = inspect_repo(ref)
    if not models or len(models) != len(index["models"]):
        raise ValueError("Unexpected model inventory")
    manifest = []
    for model in models:
        name = model.stem
        if name in index["seeds"]:
            raise ValueError("Seed conflicts with target")
        with connect(raw) as con:
            if con.execute(
                "select 1 from information_schema.tables where lower(table_name)=lower(?)", [name]
            ).fetchone():
                raise ValueError("Target already present")
        deps = set()

        def walk(node):
            for dep in index["upstream"].get(node, []):
                if dep in index["models"] and dep not in deps:
                    deps.add(dep)
                    walk(dep)

        walk(name)
        if name in deps:
            raise ValueError("Cyclic reference")
        src = ROOT / "tasks" / name
        src.mkdir(parents=True)
        shutil.copyfile(ref / "dbt_project.yml", src / "dbt_project.yml")
        for folder in ("seeds", "macros", "dbt_packages"):
            if (ref / folder).is_dir():
                shutil.copytree(ref / folder, src / folder)
        for dep in deps:
            path = index["models"][dep]["path"]
            (src / path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ref / path, src / path)
        (src / "models").mkdir(exist_ok=True)
        declared = False
        for path in (ref / "models").rglob("*"):
            if path.suffix not in (".yml", ".yaml", ".md"):
                continue
            dest = src / path.relative_to(ref)
            dest.parent.mkdir(parents=True, exist_ok=True)
            if path.suffix == ".md":
                shutil.copyfile(path, dest)
                continue
            doc = document(path)
            if "models" in doc:
                doc["models"] = [item for item in doc["models"] if item["name"] in deps | {name}]
                declared |= any(x["name"] == name for x in doc["models"])
            dest.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf8")
        if not declared:
            (src / "models/_task.yml").write_text(
                yaml.safe_dump(dict(version=2, models=[dict(name=name)]))
            )
        if any(p.stem == name for p in (src / "models").rglob("*.sql")):
            raise ValueError("Target leaked")
        manifest.append(dict(name=name, path=model.relative_to(SOURCE).as_posix()))
    save(ROOT / "manifest.json", manifest)
    print("Prepared", len(manifest), "targets with an isolated reference build")


def infer():
    frozen = verify()
    cfg, key = configuration()
    if asdict(cfg) != frozen["config"]:
        raise ValueError("Configuration changed")
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for entry in load(ROOT / "manifest.json"):
        name = entry["name"]
        dest = ROOT / "predictions" / name
        if (dest / "checkpoint.json").exists():
            state = load(dest / "checkpoint.json")
            if state["status"] not in ("running", "paused"):
                continue
        objective = f"Implement the missing dbt model {name} at {entry['path']}. Reconstruct the complete transformation from project documentation, tests, available upstream models and raw inputs. Follow the project's naming, grain and metric conventions. Change only the requested file."
        result = solve(
            "fresh-study",
            name,
            objective,
            ROOT / "tasks" / name,
            ROOT / "inputs.duckdb",
            dest,
            frozen["version"],
            client,
        )
        print(name, result["status"], flush=True)
        if result["status"] == "paused":
            return
    save(ROOT / "finished.json", dict(ended=now()))


def assess_fresh(prediction, reference, name, ran):
    # Persisted dbt views name their original DuckDB catalog. Reopen both copies
    # with their original basename and materialize just the evaluated relation.
    import tempfile

    from sql_engineering_agent.repository import quote

    with tempfile.TemporaryDirectory(dir=ROOT) as tmp:

        def snapshot(db, role):
            dest = Path(tmp) / (role + ".duckdb")
            if not db.is_file():
                return dest
            local = Path(tmp) / role / "inputs.duckdb"
            local.parent.mkdir()
            shutil.copyfile(db, local)
            with duckdb.connect(
                str(local),
                config={"autoload_known_extensions": False, "autoinstall_known_extensions": False},
            ) as c:
                escaped = str(dest.resolve()).replace("'", "''")
                c.execute(f"attach '{escaped}' as result")
                c.execute("set enable_external_access=false")
                table = quote(name)
                if c.execute(
                    "select 1 from information_schema.tables where table_catalog='inputs' and table_schema='main' and table_name=?",
                    [name],
                ).fetchone():
                    c.execute(f"create table result.main.{table} as select * from inputs.main.{table}")
            return dest

        return assess(
            snapshot(prediction, "actual"),
            snapshot(reference, "expected"),
            [name],
            {name} if ran else set(),
        )


def score():
    frozen = verify()
    if not (ROOT / "finished.json").exists():
        raise ValueError("Finish all predictions first")
    cases = []
    for entry in load(ROOT / "manifest.json"):
        name = entry["name"]
        folder = ROOT / "predictions" / name
        state = load(folder / "checkpoint.json")
        candidate = load(folder / "prediction.json") if (folder / "prediction.json").exists() else {}
        row = state["history"][state["best"]] if state["best"] >= 0 else {}
        ran = any(
            s["command"] == "run" and s["nodes"].get("model." + row["project"] + "." + name) == "success"
            for s in row.get("steps", [])
        )
        check = assess_fresh(folder / "prediction.duckdb", ROOT / "reference/inputs.duckdb", name, ran)
        trace = records(folder / "trace.jsonl")
        correct_scope = state["status"] == "passed" and list(candidate) == [entry["path"]]
        cases.append(
            dict(
                task=name,
                **check,
                ran=ran,
                changed_files=row.get("changed_files", []),
                compiled=any(s["command"] == "compile" and s["code"] == 0 for s in row.get("steps", [])),
                compile_attempted=any(s["command"] == "compile" for s in row.get("steps", [])),
                repaired=sum(t["event"] == "repair_started" for t in trace),
                checks=state["status"] == "passed",
                reason=state["reason"],
                strict=bool(correct_scope and check["full_match"]),
                seconds=state["duration"],
                calls=sum(t["event"] == "model_requested" for t in trace),
                tokens=sum(
                    t.get("input", 0) + t.get("output", 0)
                    for t in trace
                    if t["event"] == "model_completed"
                ),
                usd=sum(t.get("cost", 0) for t in trace),
            )
        )
    totals = {
        k: sum(c[k] for c in cases)
        for k in (
            "strict",
            "exact_schema",
            "ran",
            "compiled",
            "compile_attempted",
            "repaired",
            "calls",
            "tokens",
            "seconds",
            "usd",
            "checks",
            "covered",
            "expected",
        )
    }
    totals.update(scheduled=len(cases), attempted=len(cases), graded=len(cases), upstream_credit=None)
    save(REPORT, dict(cohort=frozen["cohort"], version=frozen["version"], totals=totals, cases=cases))
    print(totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["release", "prepare", "infer", "score"])
    stage = parser.parse_args().stage
    globals()[stage]()

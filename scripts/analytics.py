"""One-shot custom dbt cohort. No answer files imported during inference."""

import hashlib
import sqlite3
import sys
from pathlib import Path
from dataclasses import asdict

import duckdb
import pandas as pd
import yaml
from check_freeze import fingerprint, digest
from sql_engineering_agent.agent import solve, save, load
from sql_engineering_agent.provider import configuration, Gemini, Ledger

ROOT = Path("runs/analytics")
LOCK = Path("configs/analytics_lock.json")
TASKS = Path("configs/analytics.txt")
INPUTS = {
    "music": (
        "7651ba378ac2fcd0dfc3c66fb101f7a7eed3ba39a612ec642b96e20702061f15",
        "Artist Album Track Invoice InvoiceLine Customer Employee PlaylistTrack",
    ),
    "store": (
        "2f4f5c68dfcd33ba27373eae48c7a4869800c68095ee0f9f0da494f83382a877",
        "Orders Order_Details Products Customers EmployeeTerritories Territories",
    ),
}


def tasks():
    for line in TASKS.read_text().splitlines():
        project, name, fields, goal = line.split("|")
        columns = [
            dict(name=f.split(":")[0], data_type="VARCHAR" if ":" in f else "BIGINT")
            for f in fields.split()
        ]
        yield project, name, columns, goal


def freeze(cfg):
    return dict(
        source=fingerprint(),
        runner=digest(Path(__file__)),
        tasks=digest(TASKS),
        variant="v9",
        config=asdict(cfg),
    )


def prepare(cfg):
    if LOCK.exists() or ROOT.exists():
        raise ValueError("Already allocated")
    for project, (sha, tables) in INPUTS.items():
        path = Path("data/analytics") / (project + ".db")
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError("Dataset changed")
        dest = ROOT / project
        dest.mkdir(parents=True)
        source = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        with duckdb.connect(str(dest / "inputs.duckdb")) as db:
            for table in tables.split():
                frame = pd.read_sql_query('select * from "' + table.replace("_", " ") + '"', source)
                frame = frame.drop(
                    columns=[
                        "Phone",
                        "Email",
                        "Address",
                        "Fax",
                        "PostalCode",
                        "FirstName",
                        "LastName",
                        "ContactName",
                        "BillingAddress",
                        "ShipAddress",
                        "ShipPostalCode",
                    ],
                    errors="ignore",
                )
                for col in frame:
                    if col.endswith("Date"):
                        frame[col] = pd.to_datetime(frame[col], format="mixed")
                db.register("batch", frame)
                db.execute(f'create table "{table}" as select * from batch')
                db.unregister("batch")
        source.close()
    save(LOCK, freeze(cfg))


def infer(cfg, key):
    if load(LOCK) != freeze(cfg):
        raise ValueError("Freeze mismatch")
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for project, name, columns, goal in tasks():
        dest = ROOT / "predictions" / name
        state = dest / "checkpoint.json"
        if state.exists() and load(state)["status"] not in ("running", "paused"):
            continue
        src = ROOT / "tasks" / name
        (src / "models").mkdir(parents=True, exist_ok=True)
        (src / "dbt_project.yml").write_text(
            yaml.safe_dump({"name": project, "version": "1.0", "config-version": 2})
        )
        (src / "models/schema.yml").write_text(
            yaml.safe_dump(dict(version=2, models=[dict(name=name, description=goal, columns=columns)]))
        )
        fields = ", ".join(f"{c['name']} {c['data_type']}" for c in columns)
        objective = (
            f"Create only models/{name}.sql as a dbt table. {goal} "
            f"Exact output names and types in order: {fields}. Explicitly cast final columns. "
            "Use physical DuckDB main tables directly, no ref or source. Monetary inputs are major currency units. "
            "Round after summing when converting to cents."
        )
        result = solve(
            "analytics", name, objective, src, ROOT / project / "inputs.duckdb", dest, "v9", client
        )
        print(name, result["status"], result["duration"], flush=True)
        if result["status"] == "paused":
            break


if __name__ == "__main__":
    cfg, key = configuration()
    if sys.argv[1] == "prepare":
        prepare(cfg)
    elif sys.argv[1] == "infer":
        infer(cfg, key)

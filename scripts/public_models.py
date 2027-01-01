"""Prepare documented model reconstruction tasks from pinned public SQL and CSV inputs."""

import hashlib
import re
import sys
from dataclasses import asdict
from pathlib import Path

import duckdb
import yaml
from check_freeze import fingerprint, digest
from sql_engineering_agent.agent import load, save, solve
from sql_engineering_agent.provider import configuration, Ledger, Gemini
from sql_engineering_agent.repository import quote
from sql_engineering_agent.execution import validate_sql

REPOS = {
    "kamilmoses/revops-analytics": "2d2ed5ec4aeb2d629ac6846f520ebbe330d2b9cb",
    "jkimdatadev/healthcare-claims-dbt": "42d4d2a604ac819e9a953340873d7bb9f0d95022",
    "FATIMA-FARMAN/fintech-bnpl-analytics": "155409dac269a9e962e7771d5f8b8033ee3d4e96",
    "nikakarumidze/yt_analytics": "ae2493130cabafb922ab5ce9567e588ba22852c8",
    "danydegheady08-lang/saas-analytics-dbt": "0a58be6425cfd82b7a4c4480c5c2e0554d325a35",
}
ROOT = Path("runs/public_models")
LOCK = Path("configs/public_models.json")
DATA = Path("data/external")


def render(sql, variables):
    deps = set()

    def relation(m):
        deps.add(m[1])
        return m[1]

    sql = re.sub(
        r"{#.*?#}|{%\s*if is_incremental\(\)\s*%}.*?{%\s*endif\s*%}|{{\s*config\(.*?\)\s*}}",
        "",
        sql,
        flags=re.S,
    )
    sql = re.sub(r"""{{\s*(?:ref\(|source\(['"]\w+['"],\s*)['"](\w+)['"]\)\s*}}""", relation, sql)
    sql = re.sub(r"""{{\s*var\(['"](\w+)['"]\)\s*}}""", lambda m: str(variables[m[1]]), sql)
    sql = re.sub(
        r"""{{\s*dbt\.split_part\('([\w()]+)',\s*"('[@_]')",\s*(\d+)\)\s*}}""",
        r"split_part(\1,\2,\3)",
        sql,
    )
    for macro, t in [
        ("int", "integer"),
        ("numeric", "decimal(18,3)"),
        ("timestamp", "timestamp"),
        ("string", "varchar"),
    ]:
        sql = re.sub(r"{{\s*dbt.type_" + macro + r"\(\)\s*}}", t, sql)
    if (
        any(x in sql for x in ("{{", "{%"))
        or not deps
        or re.search(r"(?i)\b(now|current_timestamp|current_date|today|random|uuid)\b", sql)
    ):
        raise ValueError("Unsupported or volatile")
    validate_sql(sql)
    return sql, sorted(deps)


def inventory(root):
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file()
        and p.suffix in (".sql", ".csv", ".yml", ".yaml")
        and not set(p.parts) & {"dbt_packages", "target", "logs"}
    )


def declarations(paths):
    result = {}
    for p in paths:
        if "models" in p.parts and p.suffix in (".yaml", ".yml"):
            for m in (yaml.safe_load(p.read_text(encoding="utf8")) or {}).get("models", []):
                cols = [
                    {"name": c["name"], "description": c.get("description", "")}
                    for c in m.get("columns", [])
                ]
                if cols or m.get("description"):
                    result[m["name"]] = dict(
                        name=m["name"], description=m.get("description", ""), columns=cols
                    )
    return result


def build(repo):
    base = DATA / repo.split("/")[1]
    files = inventory(base)
    conf = yaml.safe_load(
        next(p for p in files if p.name == "dbt_project.yml").read_text(encoding="utf8")
    )
    docs = declarations(files)
    variables = conf.get("vars", {})
    types = conf.get("seeds", {}).get(conf["name"], {})
    models = {p.stem: p for p in files if p.suffix == ".sql" and "models" in p.parts}
    dest = ROOT / base.name
    dest.mkdir(parents=True)
    db = dest / "reference.duckdb"
    available = set()
    pending = {}
    reasons = {}
    done = {}
    with duckdb.connect(
        str(db), config={"autoload_known_extensions": False, "autoinstall_known_extensions": False}
    ) as c:
        for p in files:
            if p.suffix != ".csv" or not p.stem.isidentifier():
                continue
            opts = (types.get(p.stem) or {}).get("+column_types", {})
            if base.name == "yt_analytics":
                schema = c.read_csv(str(p.resolve()), header=True, sample_size=-1)
                opts = {k: "varchar" for k, t in zip(schema.columns, schema.types) if str(t) == "DATE"}
            c.read_csv(
                str(p.resolve()), header=True, sample_size=-1, **({"dtype": opts} if opts else {})
            ).create(p.stem)
            available.add(p.stem)
        c.execute("set enable_external_access=false")
        c.execute("set threads=1")
        for n, p in models.items():
            try:
                pending[n] = render(p.read_text(encoding="utf8"), variables)
            except (ValueError, KeyError):
                reasons[n] = "unsupported"
        while pending:
            before = len(pending)
            for n, (sql, deps) in list(pending.items()):
                if not set(deps) <= available:
                    continue
                del pending[n]
                try:
                    stmt = c.extract_statements(sql)
                    if len(stmt) != 1 or stmt[0].type != duckdb.StatementType.SELECT:
                        raise ValueError("Not SELECT")
                    c.execute(f"create table {quote(n)} as {sql}")
                    available.add(n)
                    if n not in docs:
                        reasons[n] = "undocumented"
                    elif not c.execute(f"select 1 from {quote(n)} limit 1").fetchone():
                        reasons[n] = "empty"
                    else:
                        done[n] = dict(
                            repo=repo, name=n, deps=deps, path=models[n].relative_to(base).as_posix()
                        )
                except duckdb.Error as exc:
                    reasons[n] = type(exc).__name__
            if len(pending) == before:
                break
    reasons.update({n: "unresolved" for n in pending})
    print(base.name, len(done), reasons, flush=True)
    return done, docs, variables, reasons


def stage(entry, doc, variables):
    name = entry["name"]
    folder = ROOT / "tasks" / name
    src = folder / "project"
    (src / "models").mkdir(parents=True)
    if name in entry["deps"]:
        raise ValueError("Target in inputs")
    (src / "dbt_project.yml").write_text(
        yaml.safe_dump({"name": "reconstruct", "version": "1.0", "config-version": 2}), encoding="utf8"
    )
    (src / "models/schema.yml").write_text(
        yaml.safe_dump({"version": 2, "models": [doc]}), encoding="utf8"
    )
    upstream = ROOT / entry["repo"].split("/")[1] / "reference.duckdb"
    with duckdb.connect(str(folder / "inputs.duckdb")) as db:
        db.execute(
            "attach '" + upstream.resolve().as_posix().replace("'", "''") + "' as src (read_only)"
        )
        for dep in entry["deps"]:
            db.execute(f"create table {quote(dep)} as select * from src.main.{quote(dep)}")
    objective = (
        f"Reconstruct only models/{name}.sql as a dbt table in DuckDB. Use the public model documentation below. "
        "Column documentation can be partial. Preserve all intended fields, names, input types and grain unless transformation is required. "
        "Direct upstream dependencies are already materialized. Query main.<table> directly without ref/source. "
        f"Upstream: {entry['deps']}. Project settings: {variables}. Documentation: {doc}"
    )
    save(folder / "objective.json", objective)
    entry["objective_hash"] = digest(folder / "objective.json")


def policy(cfg):
    return dict(
        source=fingerprint(),
        runner=digest(Path(__file__)),
        repositories=REPOS,
        variant="v6",
        config=asdict(cfg),
    )


def prepare():
    if ROOT.exists():
        raise ValueError("Use a clean run directory")
    cfg, _ = configuration()
    projects = {repo: build(repo) for repo in REPOS}
    entries = []
    for repo, (done, docs, variables, _) in projects.items():
        for name, entry in done.items():
            entries.append(entry)
    entries.sort(key=lambda e: (not e["name"].startswith("stg_"), e["name"], e["repo"]))
    if len(entries) < 30 or len({e["name"] for e in entries}) != len(entries):
        raise ValueError("Insufficient eligible models or ambiguous names")
    for e in entries[:30]:
        _, docs, variables, _ = projects[e["repo"]]
        stage(e, docs[e["name"]], variables)
    lock = dict(
        policy=policy(cfg),
        cases=entries[:30],
        reserve=[e["name"] for e in entries[30:]],
        excluded={r: p[3] for r, p in projects.items()},
        inputs={
            p.as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for r in REPOS
            for p in inventory(DATA / r.split("/")[1])
        },
    )
    if LOCK.exists():
        if lock != load(LOCK):
            raise ValueError("Cohort differs")
    else:
        save(LOCK, lock)


def infer():
    cfg, key = configuration()
    lock = load(LOCK)
    if policy(cfg) != lock["policy"]:
        raise ValueError("Release changed")
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for e in lock["cases"]:
        name = e["name"]
        task = ROOT / "tasks" / name
        dest = ROOT / "predictions" / name
        state = dest / "checkpoint.json"
        if state.exists() and load(state)["status"] not in ("running", "paused"):
            continue
        if digest(task / "objective.json") != e["objective_hash"]:
            raise ValueError("Objective changed")
        result = solve(
            "public-models",
            name,
            load(task / "objective.json"),
            task / "project",
            task / "inputs.duckdb",
            dest,
            "v6",
            client,
        )
        print(name, result["status"], round(result["duration"], 2), flush=True)
        if result["status"] == "paused":
            return


if __name__ == "__main__":
    {"prepare": prepare, "infer": infer}[sys.argv[1]]()

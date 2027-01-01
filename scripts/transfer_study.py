"""Second cohort. Materialize a small literal subset of public dbt expressions, never execute Jinja."""

import hashlib
import re
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import requests

import public_models as study
from check_freeze import digest
from grounded_study import FREEZE, release, verify_task, TRACK
from sql_engineering_agent.agent import load, save, solve
from sql_engineering_agent.provider import configuration, Ledger, Gemini

REVISIONS = {
    "hoangcodeit/dbt-duckdb": "558653296d398cc2b9cda2e2bf84a7ea7455fc5b",
    "dbt-labs/jaffle-shop": "5beb145b00f5465ec759cfcdd9745e858818cf95",
}
ROOT = Path("runs/transfer")
DATA = Path("data/blind")
LOCK = Path("configs/transfer.json")


def translate(s):
    s = re.sub(r"{{\s*cents_to_dollars\('(\w+)'\)\s*}}", r"(\1 / 100)::numeric(16,2)", s)
    s = re.sub(r"{{\s*dbt\.date_trunc\('day',\s*'(\w+)'\)\s*}}", r"date_trunc('day',\1)", s)

    def surrogate(m):
        def field(k):
            return f"coalesce(cast({k} as varchar), '_dbt_utils_surrogate_key_null_')"

        return f"md5({field(m[1])} || '-' || {field(m[2])})"

    return re.sub(r"{{\s*dbt_utils\.generate_surrogate_key\(\['(\w+)',\s*'(\w+)'\]\)\s*}}", surrogate, s)


def fetch():
    DATA.mkdir(exist_ok=True, parents=True)
    for repo, rev in REVISIONS.items():
        path = DATA / (repo.split("/")[1] + ".zip")
        if path.exists():
            continue
        r = requests.get(f"https://codeload.github.com/{repo}/zip/{rev}", timeout=60)
        r.raise_for_status()
        with path.open("xb") as f:
            f.write(r.content)


def extract(repo, rev):
    name = repo.split("/")[1]
    base = ROOT / "sources" / name
    hashes = {}
    with zipfile.ZipFile(DATA / (name + ".zip")) as archive:
        if archive.comment.decode() != rev:
            raise ValueError("Revision changed")
        for info in archive.infolist():
            raw = info.filename
            if "/" not in raw or "\\" in raw or ":" in raw:
                continue
            path = Path(raw.split("/", 1)[1])
            if (
                not path.parts
                or ".." in path.parts
                or path.is_absolute()
                or not (
                    path.as_posix() == "dbt_project.yml"
                    or path.parts[0] == "models"
                    and path.suffix in (".sql", ".yml", ".yaml")
                    or path.parts[0] == "seeds"
                    and path.suffix == ".csv"
                )
            ):
                continue
            if info.file_size > 20_000_000:
                raise ValueError("Oversize input")
            data = archive.read(info)
            hashes[path.as_posix()] = hashlib.sha256(data).hexdigest()
            dest = base / path
            dest.parent.mkdir(exist_ok=True, parents=True)
            if dest.suffix == ".sql":
                data = translate(data.decode("utf8")).encode()
            with dest.open("xb") as f:
                f.write(data)
    return hashes


def prepare():
    if ROOT.exists():
        raise ValueError("Use a clean transfer run")
    if load(FREEZE) != release(configuration()[0]):
        raise ValueError("Agent changed")
    manifest = dict(
        revisions=REVISIONS,
        runner=digest(Path(__file__)),
        release=digest(FREEZE),
        cases=[],
        inputs={},
        excluded={},
    )
    for repo, rev in REVISIONS.items():
        name = repo.split("/")[1]
        manifest["inputs"][repo] = extract(repo, rev)
        with patch.object(study, "DATA", ROOT / "sources"), patch.object(study, "ROOT", ROOT / name):
            done, docs, variables, reasons = study.build(repo)
            manifest["excluded"][repo] = reasons
            for model, e in sorted(done.items()):
                study.stage(e, docs[model], variables)
                manifest["cases"].append(e)
    if LOCK.exists():
        if load(LOCK) != manifest:
            raise ValueError("Transfer cohort changed")
    else:
        save(LOCK, manifest)


def verify():
    manifest = load(LOCK)
    if (
        manifest["runner"] != digest(Path(__file__))
        or manifest["release"] != digest(FREEZE)
        or load(FREEZE) != release(configuration()[0])
    ):
        raise ValueError("Changed transfer configuration")
    return manifest["cases"]


def infer():
    entries = verify()
    cfg, key = configuration()
    client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    for e in entries:
        name = e["name"]
        slug = e["repo"].split("/")[1]
        task = ROOT / slug / "tasks" / name
        dest = ROOT / slug / TRACK / name
        state = dest / "checkpoint.json"
        if state.exists() and load(state)["status"] not in ("running", "paused"):
            continue
        verify_task(e, task)
        result = solve(
            "transfer-" + slug,
            name,
            load(task / "objective.json"),
            task / "project",
            task / "inputs.duckdb",
            dest,
            TRACK,
            client,
        )
        print(slug, name, result["status"], len(result["history"]), flush=True)
        if result["status"] == "paused":
            return


if __name__ == "__main__":
    {"fetch": fetch, "prepare": prepare, "infer": infer}[sys.argv[1]]()

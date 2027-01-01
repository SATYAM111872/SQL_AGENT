"""Eligibility checks for unseen models. Never run repository Python or dbt hooks."""

import hashlib
import sys
import zipfile
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import requests
import public_models as public
from check_freeze import digest
from sql_engineering_agent.agent import load, save
from sql_engineering_agent.repository import SAFE

ROOT = Path("runs/prospective")
DATA = Path("data/prospective")
POOL = Path("configs/prospective_pool.json")
LOCK = Path("configs/prospective_tasks.json")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fetch():
    DATA.mkdir(parents=True, exist_ok=True)
    for repo, revision in load(POOL).items():
        archive = DATA / (revision + ".zip")
        if archive.exists():
            continue
        response = requests.get(f"https://codeload.github.com/{repo}/zip/{revision}", timeout=60)
        response.raise_for_status()
        with archive.open("xb") as out:
            out.write(response.content)


def unpack(repo, revision):
    root = ROOT / "sources" / repo.split("/")[1]
    with zipfile.ZipFile(DATA / (revision + ".zip")) as z:
        if z.comment.decode() != revision:
            raise ValueError("Unexpected revision")
        projects = [
            s for s in z.namelist() if s.endswith("/dbt_project.yml") and "/dbt_packages/" not in s
        ]
        if len(projects) != 1:
            raise ValueError("Require one project")
        prefix = projects[0].removesuffix("dbt_project.yml")
        for item in z.infolist():
            if not item.filename.startswith(prefix) or item.is_dir():
                continue
            rel = item.filename[len(prefix) :]
            p = Path(rel)
            if not rel or ":" in rel or ".." in p.parts or p.is_absolute() or chr(92) in rel:
                raise ValueError("Bad path")
            if not (
                rel == "dbt_project.yml"
                or p.parts[0] in ("models", "tests")
                and p.suffix in (".yml", ".yaml", ".sql")
                or p.parts[0] == "seeds"
                and p.suffix == ".csv"
            ):
                continue
            if item.file_size > 12_000_000:
                raise ValueError("Large fixture")
            target = root / p
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as out:
                out.write(z.read(item))
    return root


def prepare():
    if ROOT.exists():
        raise ValueError("Require a clean directory")
    pool = load(POOL)
    history = set(load(public.LOCK)["inputs"].values())
    for files in load(Path("configs/transfer.json"))["inputs"].values():
        history.update(files.values())
    manifest = dict(repos=pool, loader=digest(Path(__file__)), inputs={}, cases=[], excluded={})
    for repo, rev in pool.items():
        project = unpack(repo, rev)
        files = public.inventory(project)
        hashes = {p.relative_to(project).as_posix(): sha(p.read_bytes()) for p in files}
        manifest["inputs"][repo] = hashes
        if any(v in history for k, v in hashes.items() if k.endswith(".csv")):
            raise ValueError("Reused fixture")
        if any(not SAFE.fullmatch(p.stem) for p in files if p.suffix == ".sql"):
            raise ValueError("Unsafe identifier")
        with (
            patch.object(public, "DATA", ROOT / "sources"),
            patch.object(public, "ROOT", ROOT / project.name),
        ):
            done, docs, variables, reasons = public.build(repo)
            for name, e in sorted(done.items()):
                key = hashes[e["path"]]
                if key in history:
                    reasons[name] = "duplicate"
                    continue
                history.add(key)
                public.stage(e, docs[name], variables)
                manifest["cases"].append(e)
            manifest["excluded"][repo] = reasons
    print("Eligible", len(manifest["cases"]), Counter(e["repo"] for e in manifest["cases"]))
    if LOCK.exists():
        if manifest != load(LOCK):
            raise ValueError("Task manifest changed")
    else:
        save(LOCK, manifest)


if __name__ == "__main__":
    {"fetch": fetch, "prepare": prepare}[sys.argv[1]]()

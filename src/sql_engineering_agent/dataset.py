"""Acquire inputs. Only setup and scoring may access evaluation_suite."""

import hashlib
import json
import random
import re
import subprocess
import uuid
import zipfile
from pathlib import Path

import requests

REV = "cafb867313aab4e674652054198f383cf4018943"
MIRROR = "cc72faa1c6953761b46ed65500f6d7c2d0605e16"
UPSTREAM = Path("data/upstream")
DBT = UPSTREAM / "spider2-dbt"
EXAMPLES = DBT / "examples"
SUITE = DBT / "evaluation_suite"
SEED = 42
# Hash normalized text so Git's Windows CRLF conversion is harmless.
UPSTREAM_SCRIPTS = {
    "setup.py": "1f75e6b38bf337d68732c615f8dd76257c552355bcba74962cf93679003576f4",
    "evaluate.py": "29d989870c1878bc4de7508a68dd4edd203c9da6773a2fae91701a163af634f5",
    "eval_utils.py": "d1d7ea59e5587340ef01237c203b8d194205e304f45dbf4232495bd68d4b2610",
}


def verify_script(path):
    content = path.read_text(encoding="utf8").encode()
    if path.is_symlink() or hashlib.sha256(content).hexdigest() != UPSTREAM_SCRIPTS[path.name]:
        raise RuntimeError("Unexpected upstream script. Restore the pinned checkout.")


def records(file):
    # Only tolerate the unfinished last span of a trace being appended to.
    raw = file.read_text(encoding="utf8")
    if file.name == "trace.jsonl" and not raw.endswith("\n"):
        raw = raw.rpartition("\n")[0]
    return [json.loads(line) for line in raw.splitlines() if line.strip()]


def tasks():
    return {r["instance_id"]: r["instruction"] for r in records(EXAMPLES / "spider2-dbt.jsonl")}


def splits(ids):
    groups = sorted({i[:-3] for i in ids})
    random.Random(SEED).shuffle(groups)
    ordered = [i for g in groups for i in sorted(ids) if i[:-3] == g]
    dev = [i for i in ordered if i[:-3] in groups[:8]]
    return {"dev": dev, "test": ordered[len(dev) :], "all": ordered}


def checkout():
    if not UPSTREAM.exists():
        subprocess.run(
            [
                "git",
                "clone",
                "--filter=blob:none",
                "--sparse",
                "https://github.com/xlang-ai/Spider2.git",
                str(UPSTREAM),
            ],
            check=True,
        )
    git = ["git", "-C", str(UPSTREAM)]
    if not (DBT / "setup.py").exists():
        subprocess.run(git + ["checkout", "--detach", REV], check=True)
        subprocess.run(git + ["sparse-checkout", "set", "spider2-dbt"], check=True)
    if subprocess.check_output(git + ["rev-parse", "HEAD"], text=True).strip() != REV:
        raise RuntimeError("Unexpected Spider2 revision")
    for f in (DBT / "setup.py", SUITE / "evaluate.py", SUITE / "eval_utils.py"):
        verify_script(f)
    ids = tasks()
    if len(ids) != 68 or any(
        not re.fullmatch(r"\w+", i) or not (EXAMPLES / i / "dbt_project.yml").is_file() for i in ids
    ):
        raise RuntimeError("Incomplete Spider2 task checkout")
    if json.loads(Path("configs/splits.json").read_text()) != splits(ids):
        raise RuntimeError("Split mismatch")


def gold_paths():
    return {
        r["instance_id"]: SUITE
        / "gold"
        / r["instance_id"]
        / Path(r["evaluation"]["parameters"]["gold"]).name
        for r in records(SUITE / "gold/spider2_eval.jsonl")
    }


def fetch(relative, dest):
    base = "https://huggingface.co"
    repo = "harborframework/harbor-datasets"
    name = "datasets/spider2-dbt/" + relative
    listing = requests.get(
        f"{base}/api/datasets/{repo}/tree/{MIRROR}/" + name.rsplit("/", 1)[0], timeout=60
    )
    listing.raise_for_status()
    entry = next(f for f in listing.json() if f["path"] == name)
    expected = entry["lfs"]["oid"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        with dest.open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError("Existing database differs from mirror")
        return
    tmp = dest.with_suffix("." + uuid.uuid4().hex[:8] + ".part")
    with requests.get(f"{base}/datasets/{repo}/resolve/{MIRROR}/{name}", stream=True, timeout=120) as r:
        if r.status_code != 200:
            raise RuntimeError(f"Download HTTP {r.status_code}")
        digest = hashlib.sha256()
        with tmp.open("wb") as out:
            for block in r.iter_content(1024 * 1024):
                digest.update(block)
                out.write(block)
    if digest.hexdigest() != expected:
        raise ValueError("Mirror checksum mismatch")
    if dest.exists():
        tmp.unlink()
    else:
        tmp.replace(dest)


def setup(source, split, limit=None, task=None):
    checkout()
    if task and task not in tasks():
        raise ValueError("Unknown benchmark ID")
    ids = [task] if task else splits(tasks())[split][:limit]
    if source == "repo":
        return
    provenance = Path("data/assets.json")
    if provenance.exists() and (json.loads(provenance.read_text()).get("source") == "Harbor mirror") != (
        source == "mirror"
    ):
        raise RuntimeError("Use separate checkouts for different database sources")
    if source == "drive":
        if any(EXAMPLES.glob("*/*.duckdb")) or any((SUITE / "gold").glob("*/*.duckdb")):
            raise RuntimeError("Use a clean checkout for upstream setup. Existing databases preserved.")
        import gdown

        archives = ("DBT_start_db.zip", "dbt_gold.zip")
        for file_id in ("1N3f7BSWC4foj-V-1C9n8M2XmgV7FOcqL", "1s0USV_iQLo4oe05QqAMnhGGp5jeejCzp"):
            if all((DBT / archive).is_file() for archive in archives):
                break
            gdown.download(id=file_id, output=str(DBT) + "/", resume=True)
        for archive in archives:
            with zipfile.ZipFile(DBT / archive) as z:
                if any(".." in Path(m).parts or Path(m).anchor or ":" in m for m in z.namelist()):
                    raise ValueError("Invalid archive path")
        import sys

        subprocess.run([sys.executable, "setup.py"], cwd=DBT, check=True)
    gold = gold_paths()
    Path("data/assets.json").write_text(
        json.dumps(
            {"source": "Harbor mirror", "revision": MIRROR}
            if source == "mirror"
            else {"source": "Spider2 Drive", "revision": REV}
        )
    )
    failed = []
    for i in ids:
        try:
            db = EXAMPLES / i / (i[:-3] + ".duckdb")
            if source == "mirror":
                fetch(f"{i}/environment/dbt_project/{db.name}", db)
                fetch(f"{i}/tests/gold.duckdb", gold[i])
            if not db.is_file() or not gold[i].is_file():
                raise FileNotFoundError(i)
            print(i, "ready", flush=True)
        except Exception as exc:
            print(i, type(exc).__name__, str(exc).split("https:")[0][:100], flush=True)
            failed.append(i)
    if failed:
        raise RuntimeError(f"Missing assets for {failed}")

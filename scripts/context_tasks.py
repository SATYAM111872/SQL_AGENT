"""Stage a new pool with the same SQL adapter and strict eligibility rules."""

import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import prepare_prospective as base
from sql_engineering_agent.agent import load, save

ROOT = Path("runs/context")
LOCK = Path("configs/context_tasks.json")
POOL = Path("configs/context_pool.json")


def prepare():
    if ROOT.exists():
        raise ValueError("Use a clean context directory")
    with (
        patch.object(base, "ROOT", ROOT),
        patch.object(base, "POOL", POOL),
        patch.object(base, "LOCK", ROOT / "screen.json"),
    ):
        base.prepare()
    manifest = load(ROOT / "screen.json")
    used = load(base.LOCK)
    history = {h for files in used["inputs"].values() for h in files.values()}
    for repo, revision in manifest["repos"].items():
        files = manifest["inputs"][repo]
        if repo in used["repos"] or any(
            h in history for p, h in files.items() if p.endswith((".sql", ".csv"))
        ):
            raise ValueError("Reused project or fixture")
        history.update(h for p, h in files.items() if p.endswith((".sql", ".csv")))
        with zipfile.ZipFile(base.DATA / (revision + ".zip")) as z:
            readmes = [
                item
                for item in z.infolist()
                if item.filename.count("/") == 1
                and item.filename.endswith("/README.md")
                and item.file_size < 100000
            ]
            if readmes:
                data = z.read(readmes[0])
                (ROOT / "sources" / repo.split("/")[1] / "README.md").write_bytes(data)
                files["README.md"] = base.sha(data)
    if LOCK.exists() and load(LOCK) != manifest:
        raise ValueError("Task manifest drift")
    if not LOCK.exists():
        save(LOCK, manifest)
    print(len(manifest["cases"]), "tasks")


def cases():
    for entry in load(LOCK)["cases"]:
        slug = entry["repo"].split("/")[1]
        yield entry, ROOT / slug, ROOT / "sources" / slug


if __name__ == "__main__":
    if sys.argv[1:] == ["fetch"]:
        with patch.object(base, "POOL", POOL):
            base.fetch()
    elif sys.argv[1:] == ["prepare"]:
        prepare()
    else:
        raise SystemExit("Use fetch or prepare")

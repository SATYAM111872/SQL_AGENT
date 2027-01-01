"""Fetch only the pinned inputs listed in the public cohort manifest."""

import hashlib
import io
import zipfile
from pathlib import Path

import requests

from public_models import LOCK, DATA, REPOS
from sql_engineering_agent.agent import load


def checked_write(base, path, sha, content):
    if path.suffix not in {".csv", ".sql", ".yaml", ".yml"} or not path.resolve().is_relative_to(
        base.resolve()
    ):
        raise ValueError("Unsafe path")
    if hashlib.sha256(content).hexdigest() != sha:
        raise ValueError("Source mismatch")
    if path.exists():
        if path.read_bytes() != content:
            raise ValueError("Refusing to overwrite local file")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as f:
        f.write(content)


def fetch():
    lock = load(LOCK)
    if lock["policy"]["repositories"] != REPOS:
        raise ValueError("Repository list changed")
    for repo, commit in REPOS.items():
        root = DATA / repo.split("/")[1]
        if not root.resolve().is_relative_to(DATA.resolve()):
            raise ValueError("Unsafe directory")
        response = requests.get(f"https://codeload.github.com/{repo}/zip/{commit}", timeout=90)
        response.raise_for_status()
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            if archive.comment.decode() != commit:
                raise ValueError("Archive revision changed")
            for file, sha in lock["inputs"].items():
                path = Path(file)
                if root not in path.parents:
                    continue
                source = f"{root.name}-{commit}/" + path.relative_to(root).as_posix()
                checked_write(root, path, sha, archive.read(source))
        print(repo, "verified")


if __name__ == "__main__":
    fetch()

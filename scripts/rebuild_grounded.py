"""Restage the historical inputs without refreezing the historical agent."""

import hashlib
from public_models import build, stage, LOCK, ROOT, DATA, REPOS, inventory
from grounded_study import verify_task, FREEZE, release
from sql_engineering_agent.agent import load
from sql_engineering_agent.provider import configuration


def rebuild():
    if ROOT.exists():
        raise ValueError("Use a clean run directory")
    if release(configuration()[0]) != load(FREEZE):
        raise ValueError("Grounded release changed")
    lock = load(LOCK)
    present = {
        p.as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for repo in REPOS
        for p in inventory(DATA / repo.split("/")[1])
    }
    if present != lock["inputs"]:
        raise ValueError("Historical inputs changed")
    projects = {repo: build(repo) for repo in REPOS}
    for entry in lock["cases"]:
        done, docs, variables, _ = projects[entry["repo"]]
        name = entry["name"]
        staged = done[name]
        stage(staged, docs[name], variables)
        if staged != entry:
            raise ValueError("Task definition changed")
        verify_task(entry, ROOT / "tasks" / name)


if __name__ == "__main__":
    rebuild()

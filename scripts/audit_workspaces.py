"""Offline staging and parse checks only. Never call a model or grade new held-out predictions."""

import tempfile
from pathlib import Path

from sql_engineering_agent.agent import save
from sql_engineering_agent.dataset import EXAMPLES
from sql_engineering_agent.execution import dbt
from sql_engineering_agent.repository import document, inspect_repo, workspace


def audit():
    out = []
    for i in ("f1001", "f1002", "f1003", "synthea001"):
        source = EXAMPLES / i
        with tempfile.TemporaryDirectory(dir="runs") as work:
            root = Path(work) / "project"
            local = workspace(source, root, source / (i[:-3] + ".duckdb"))
            assert "post-hook" not in str(document(root / "dbt_project.yml").get("seeds"))
            assert local.is_file() and local.parent == root
            repo = inspect_repo(root)
            steps = dbt(root, ["parse"], [], 90)
            result = dict(
                task=i,
                staged=True,
                model_count=len(repo["models"]),
                bindings=len(repo["input_bindings"]),
                unresolved_outputs=[
                    n for n in repo["missing"] if n in repo["declarations"] and repo["downstream"].get(n)
                ],
                parse=steps[0]["code"] == 0,
            )
            print(result, flush=True)
            if not result["parse"]:
                print((steps[0]["stdout"] + steps[0]["stderr"])[:380])
            out.append(result)
    save(Path("reports/workspace_audit.json"), out)


if __name__ == "__main__":
    audit()

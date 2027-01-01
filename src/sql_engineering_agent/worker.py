"""dbt CLI subprocess entry point. Never import from the project directory."""

import io
import json
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path


def check_compiled(models):
    """Inspect SQL after dbt expands templates, before any run is allowed."""
    import duckdb

    manifest = json.loads(Path("target/manifest.json").read_text(encoding="utf8"))
    checked = set()
    project = manifest.get("metadata", {}).get("project_name")
    with duckdb.connect(config={"enable_external_access": False}) as con:
        for node in manifest["nodes"].values():
            if node["resource_type"] != "model" or node["name"] not in models:
                continue
            if project and node.get("package_name") != project:
                continue
            sql = node.get("compiled_code")
            if sql:
                checked.add(node["name"])
                statements = con.extract_statements(sql)
                if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
                    raise ValueError("unsafe_sql: expanded query must be a single SELECT")
    if set(models) - checked:
        raise ValueError(
            "compile error: no expanded SQL for " + ", ".join(sorted(set(models) - checked))
        )


if __name__ == "__main__":
    start = time.monotonic()
    from dbt.cli.main import dbtRunner

    for command in sys.argv[1].split(","):
        args = [command, "--profiles-dir", ".", "--project-dir", ".", "--quiet", "--no-use-colors"]
        if command != "parse" and sys.argv[2:]:
            args.extend(["--select", *["+" + n for n in sys.argv[2:]]])
        if command in ("run", "build"):
            args.append("--full-refresh")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = dbtRunner().invoke(args)
        nodes = {}
        path = Path("target/run_results.json")
        if command != "parse" and path.exists() and not result.exception:
            nodes = {
                n["unique_id"]: n["status"]
                for n in json.loads(path.read_text(encoding="utf8"))["results"]
            }
        report = dict(
            command=command,
            code=int(not result.success),
            stdout=out.getvalue()[-3500:],
            stderr=(err.getvalue() + str(result.exception or ""))[-1800:],
            duration=time.monotonic() - start,
            nodes=nodes,
        )
        if result.success and command == "compile" and "run" in sys.argv[1].split(","):
            try:
                check_compiled(set(sys.argv[2:]))
            except Exception as exc:
                report.update(code=1, stderr=str(exc)[:1200])
        print("DBT_EVENT " + json.dumps(report), flush=True)
        if report["code"]:
            sys.exit(1)
        start = time.monotonic()

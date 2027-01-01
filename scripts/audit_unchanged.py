"""Evaluation only. Do not import in the solver or feed audit data to generation."""

import filecmp
import tempfile
from pathlib import Path

import duckdb

from sql_engineering_agent.agent import load, save
from sql_engineering_agent.dataset import EXAMPLES, SUITE, gold_paths, records
from sql_engineering_agent.evaluation import run_path, score_one
from sql_engineering_agent.repository import quote


def compare(conn, table, indices):
    """Compare exact row bags for same-named columns. No rows are exported."""
    name = quote(table)

    def schema(alias):
        return [
            (col[0], str(col[1]))
            for col in conn.execute(f"select * from {alias}.{name} limit 0").description
        ]

    left, right = schema("original"), schema("expected")
    cols = [right[j] for j in indices] if indices else right
    same_names = all(n in dict(left) for n, _ in cols)
    same_types = all(dict(left).get(n) == t for n, t in cols)
    identical = None
    if same_names:
        fields = ", ".join(quote(n) for n, _ in cols)
        a, b = [f"select {fields} from {alias}.{name}" for alias in ("original", "expected")]
        identical = not conn.execute(
            f"select exists((({a}) except all ({b})) union all (({b}) except all ({a})))"
        ).fetchone()[0]
    return dict(
        full_schema_match=left == right,
        selected_names_present=same_names,
        selected_types_match=same_types,
        selected_row_bag_match=identical,
    )


def audit():
    root = run_path("0aedbbe2b4cd")
    params = {
        r["instance_id"]: r["evaluation"]["parameters"]
        for r in records(SUITE / "gold/spider2_eval.jsonl")
    }
    entries = []
    for task in ["divvy001", "mrr001", "mrr002", "retail001", "quickbooks003"]:
        original = EXAMPLES / task / (task[:-3] + ".duckdb")
        folder = root / task
        if not filecmp.cmp(original, folder / "prediction.duckdb", shallow=False):
            raise RuntimeError("Original and prediction diverged")
        with tempfile.TemporaryDirectory(dir="runs") as tmp:
            out = Path(tmp)
            empty = out / "empty.duckdb"
            with duckdb.connect(str(empty)):
                pass
            control = score_one(out / "empty", task, empty, timeout=900)
            score = score_one(out / "unmodified", task, original, timeout=900)
            with duckdb.connect(
                config={"threads": 2, "memory_limit": "2GB", "autoload_known_extensions": False}
            ) as c:
                for alias, path in [("original", original), ("expected", gold_paths()[task])]:
                    escaped = str(path.resolve()).replace("'", "''")
                    c.execute(f"attach '{escaped}' as {alias} (read_only)")
                c.execute("set enable_external_access=false")
                p = params[task]
                comparisons = [
                    compare(c, t, cols)
                    for t, cols in zip(p["condition_tabs"], p["condition_cols"], strict=True)
                ]
            entries.append(
                dict(
                    task=task,
                    prediction_identical=True,
                    original_equals_expected_file=filecmp.cmp(
                        original, gold_paths()[task], shallow=False
                    ),
                    saved=load(folder / "score.json")["score"],
                    unchanged_control=score,
                    empty_control=control,
                    comparisons=comparisons,
                )
            )
            print(task, score, control, comparisons, flush=True)
            save(Path("reports/unchanged_audit.json"), entries)


if __name__ == "__main__":
    audit()

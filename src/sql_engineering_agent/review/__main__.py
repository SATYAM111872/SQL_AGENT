"""Inspect a generated top-level model and optionally request one verified revision."""

import argparse
import json
from pathlib import Path

from ..provider import configuration, Gemini, Ledger
from .runner import review


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project",
        required=True,
        type=Path,
        help="Project containing documentation and downstream consumers",
    )
    parser.add_argument(
        "--prediction",
        required=True,
        type=Path,
        help="Prior agent output directory with contract and prediction files",
    )
    parser.add_argument("--model", required=True)
    parser.add_argument(
        "--output", required=True, type=Path, help="New directory for evidence and selected.json"
    )
    parser.add_argument("--database", type=Path, help="Original input DuckDB database for repair")
    parser.add_argument(
        "--repair", action="store_true", help="Allow one Gemini revision for concrete violations"
    )
    args = parser.parse_args()
    client = None
    if args.repair:
        if not args.database or not args.database.is_file() or args.database.suffix != ".duckdb":
            parser.error("Repair requires --database with the original input DuckDB file")
        cfg, key = configuration()
        Path("runs").mkdir(exist_ok=True)
        client = Gemini(cfg, key, Ledger(Path("runs/budget.sqlite"), cfg))
    if args.output.exists():
        parser.error("Output directory already exists")
    result = review(args.project, args.prediction, args.database, args.output, args.model, client)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

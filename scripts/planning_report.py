"""Build a self-contained view of every paired result. No network or private files."""

import json
import sys
from pathlib import Path

from score_planning import OUT, archived, report
from sql_engineering_agent.agent import load


def payload(group):
    source = load(OUT / (group + ".json"))
    if source != report(group, source["cases"]):
        raise ValueError("Summary drift")
    cases = source["cases"]
    if group == "dev":
        reviews = archived([dict(task=row["task"], repo=row["repo"], **row["A"]) for row in cases])
        for row, review in zip(cases, reviews, strict=True):
            row["R"] = review
    metrics = "strict covered expected wrong_types extra missing compiled ran requests seconds tokens usd".split()
    return [
        dict(
            repo=c["repo"],
            task=c["task"],
            evidence=c["evidence"],
            **{arm: {k: c[arm][k] for k in metrics} for arm in source["summary"]},
        )
        for c in cases
    ]


def render(data):
    text = Path(__file__).with_name("planning_explorer.html").read_text(encoding="utf8")
    blob = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c").replace("&", r"\u0026")
    return text.replace("__CASES__", blob)


if __name__ == "__main__":
    page = render({k: payload(k) for k in ("holdout", "dev")})
    path = OUT / "explorer.html"
    if sys.argv[1:] == ["--check"]:
        if path.read_text(encoding="utf8") != page:
            raise ValueError("Explorer drift")
    elif not sys.argv[1:]:
        path.write_text(page, encoding="utf8")
    else:
        raise SystemExit("Use --check to verify")

"""Render the public development report from allowlisted task metrics."""

import json
from pathlib import Path


def compact(cases):
    return {
        c["task"]: {
            "covered": c["covered"],
            "expected": c["expected"],
            "strict": c["strict"],
            "schema": c["exact_schema"],
            "checks": c["checks"],
            "s": round(c["seconds"], 2),
            "reason": c["reason"].replace("_", " "),
        }
        for c in cases
        if "expected" in c
    }


def generate(root):
    def read(name):
        return json.loads((root / name).read_text(encoding="utf8"))

    old = read("contracts/study.json")
    spider = next(row for row in old["runs"] if row["version"] == "v6")
    pairs = [
        ("Jaffle Shop", read("contracts/fresh.json"), read("lineage/reconstruction.json")),
        ("Spider2", spider, read("lineage/spider.json")["current"]),
    ]
    data = {}
    for name, a, b in pairs:
        previous, current = compact(a["cases"]), compact(b["cases"])
        if previous.keys() != current.keys() or any(
            previous[n]["expected"] != current[n]["expected"] for n in previous
        ):
            raise ValueError("Unmatched cohorts")
        data[name] = {"baseline": previous, "revised": current, "scheduled": b["totals"]["scheduled"]}
    template = Path(__file__).with_name("lineage_report.html").read_text(encoding="utf8")
    dest = root / "lineage" / "comparison.html"
    dest.write_text(
        template.replace("__DATA__", json.dumps(data).replace("<", r"\u003c")), encoding="utf8"
    )


if __name__ == "__main__":
    generate(Path("reports"))

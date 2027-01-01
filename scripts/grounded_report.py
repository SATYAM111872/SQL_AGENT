"""Generate a portable, offline task explorer using only reviewed aggregate artifacts."""

import json
from pathlib import Path
from score_grounded import OUT, BASE, verify
from sql_engineering_agent.agent import load


def page():
    verify(False)
    verify(True)
    template = Path(__file__).with_name("explorer.html").read_text(encoding="utf8")
    payload = {
        name: load(path)["cases"]
        for name, path in [
            ("paired", OUT / "paired.json"),
            ("transfer", OUT / "transfer.json"),
            ("base", BASE),
        ]
    }
    for label in ("paired", "transfer"):
        reviews = load(Path("reports/review") / (label + ".json"))["cases"]
        for case, review in zip(payload[label], reviews, strict=True):
            if (case["task"], case["repo"]) != (review["task"], review["repo"]):
                raise ValueError("Wrong pairing")
            case["review"] = review
    # Keep report text out of HTML markup even if future repository names contain < or &.
    blob = json.dumps(payload, separators=(",", ":")).replace("<", r"\u003c").replace("&", r"\u0026")
    return template.replace("__CASES__", blob)


if __name__ == "__main__":
    import sys

    path = OUT / "explorer.html"
    rendered = page()
    if "--check" in sys.argv:
        if path.read_text(encoding="utf8") != rendered:
            raise ValueError("Regenerate report")
    else:
        path.write_text(rendered, encoding="utf8")

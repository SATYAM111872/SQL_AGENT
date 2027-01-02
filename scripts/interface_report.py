"""Offline per-model explorer for the paired study and intermediate replays."""

import json
import sys
from pathlib import Path

import interface_effects as effects
from sql_engineering_agent.agent import load


def render():
    study = load(effects.study.OUT)
    effects_report = load(effects.OUT)
    intermediate = effects_report["cases"]
    if study != effects.study.report(
        study["cases"], study["batches"]
    ) or effects_report != effects.summarize(study["cases"], intermediate):
        raise ValueError("Invalid source report")
    keys = "ran strict covered expected missing extra wrong_types".split()
    cases = []
    for first, second in zip(study["cases"], intermediate, strict=True):
        row = {**first, **second}
        cases.append(
            [row["repo"], row["task"], [[row[stage][k] for k in keys] for stage in effects.STAGES]]
        )
    template = Path(__file__).with_name("interface_explorer.html").read_text(encoding="utf8")
    data = json.dumps(cases, separators=(",", ":")).replace("<", r"\u003c").replace("&", r"\u0026")
    return template.replace("__CASES__", data)


if __name__ == "__main__":
    path = effects.OUT.with_name("explorer.html")
    page = render()
    if sys.argv[1:] == ["--check"]:
        if path.read_text(encoding="utf8") != page:
            raise ValueError("Explorer drift")
    elif not sys.argv[1:]:
        path.write_text(page, encoding="utf8")
    else:
        raise SystemExit("Use --check to verify")

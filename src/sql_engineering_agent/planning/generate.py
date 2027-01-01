"""One generation request. Isolate published project evidence from the dbt workspace."""

from dataclasses import replace
import time

from ..agent import load, save, solve
from ..grounding import STRICT
from ..repository import project_root
from ..review.evidence import collect


def requirements(project, name, request):
    info = collect(project_root(project.resolve()), name)
    extra = sorted(info["consumers"].keys() - info["declared"].keys())
    tests = {k: v["tests"] for k, v in info["declared"].items() if v["tests"]}
    restricted = info["enforced"] or bool(STRICT.search(request))
    return dict(
        consumed=sorted(info["consumers"]),
        additional=[] if restricted else extra,
        conflicts=extra if restricted else [],
        tests=tests,
        enforced=info["enforced"],
    )


def enrich(prompt, evidence, name):
    ctx = prompt["context"]
    spec = ctx["output_contract"][name]
    if evidence["additional"] and "exact_projection" in spec:
        spec["documented_subset"] = spec.pop("exact_projection")
        spec["projection_mode"] = "partial"
    ctx["public_requirements"] = evidence
    ctx["requirements"] += (
        " Use public_requirements before writing SQL. The tests constrain the OUTPUT. "
        "Implement unique keys at the specified grain, non-null requirements and allowed categories. "
        "Include every additional field used by a downstream model as an output even if undocumented. "
        "For documented_subset and minimum_projection combine these requirements with intended business fields, "
        "preserving other attributes where appropriate. Rename an input to its intended alias once instead of "
        "returning both. Do not select downstream tables. Ignore conflicting consumer demands in conflicts. "
        "Do not invent rows, constants or arbitrary defaults to satisfy tests."
    )
    return prompt


class OneShot:
    def __init__(self, client, name, interface):
        self.cfg = replace(client.cfg, repairs=0)
        self.client = client
        self.name = name
        self.interface = interface

    def ask(self, task, prompt, kind, schema, trace, deadline):
        if kind != "generate":
            raise ValueError("Only a single generation is supported")
        if self.interface is not None:
            enrich(prompt, self.interface, self.name)
        return self.client.ask(task, prompt, kind, schema, trace, deadline)


def generate(project, task, name, dest, client, run, control=False):
    start = time.monotonic()
    request = load(task / "objective.json")
    evidence = None if control else requirements(project, name, request)
    dest.mkdir(parents=True, exist_ok=True)
    save(dest / "requirements.json", evidence)
    result = solve(
        run,
        name,
        request,
        task / "project",
        task / "inputs.duckdb",
        dest,
        "grounded",
        OneShot(client, name, evidence),
    )
    save(dest / "timing.json", dict(seconds=time.monotonic() - start))
    return result

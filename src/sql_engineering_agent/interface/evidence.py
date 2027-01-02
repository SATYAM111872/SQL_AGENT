"""Turn public dbt metadata and physical input statistics into field-level constraints."""

from collections import defaultdict
import re

from ..contracts import rules
from ..grounding import SECRET
from ..repository import document
from ..review.evidence import paths


def normalize(s):
    return re.sub("[^a-z0-9]", "", s.casefold())


def public_context(project, name, inputs):
    """Only access YAML declarations. Include the grain and meaning of the direct inputs."""
    upstream = {}
    tests = []
    for path in paths(project.resolve(), "models"):
        if path.suffix == ".sql":
            continue
        doc = document(path)
        sources = [m for src in doc.get("sources") or [] for m in src.get("tables") or []]
        for m in list(doc.get("models") or []) + list(doc.get("seeds") or []) + sources:
            key = m.get("name")
            if key == name:
                for rule, opts in rules(m.get("data_tests") or m.get("tests")):
                    if isinstance(opts, dict) and rule.endswith("expression_is_true"):
                        clause = opts.get("expression")
                        if isinstance(clause, str) and len(clause) < 180 and not SECRET.search(clause):
                            tests.append(clause)
            if key not in inputs or key == name:
                continue
            hints = {}
            for c in m.get("columns") or []:
                k = c["name"]
                if k in inputs[key]["columns"] and c.get("description") and not SECRET.search(k):
                    hints[k] = str(c["description"])[:110]
            if hints or m.get("description"):
                upstream[key] = dict(purpose=str(m.get("description") or "")[:320], fields=hints)
    return upstream, tests


def build(project, contract):
    c = contract
    inputs = c["inputs"]
    published = c["published"]
    target = c["model"]
    require = list(dict.fromkeys([*published, *c["required_by_consumers"]]))
    index = defaultdict(list)
    unique = {}
    for table, meta in inputs.items():
        unique[table] = []
        for k in meta["columns"]:
            if SECRET.search(k):
                continue
            index[normalize(k)].append((table, k))
            profile = meta["counts"].get(k, {})
            if meta["rows"] and profile.get("distinct") == meta["rows"] and not profile.get("nulls"):
                unique[table].append(k)
    candidates = {}
    for k in require:
        opts = index[normalize(k)]
        if len(opts) == 1:
            table, field = opts[0]
            candidates[k] = [table, field, inputs[table]["columns"][field]]
    joins = []
    for occurrences in index.values():
        if len(occurrences) < 2 or not any(re.search(r"(?i)(_id|_key|_sk)$", k) for _, k in occurrences):
            continue
        joins.append(
            [
                [table, k, "unique" if k in unique[table] else "unknown_or_repeated"]
                for table, k in occurrences
            ]
        )
    rich = sum(bool(v.get("type") or v.get("description")) for v in published.values())
    dense = len(published) >= 3 and rich >= 0.8 * len(published)
    if c["projection"] == "exact":
        mode = "exact"
    elif dense and not c["required_by_consumers"]:
        mode = "likely_complete"
    else:
        mode = "partial"
    if mode == "partial" and c["roles"] and target.startswith(("fact_", "fct_")):
        bases = [table for table in inputs if all(key in inputs[table]["columns"] for key in c["roles"])]
        if len(bases) == 1 and any(
            k in unique[bases[0]] and rule.get("tests", {}).get("unique")
            for k, rule in published.items()
        ):
            for field in inputs[bases[0]]["columns"]:
                if field not in require and not SECRET.search(field):
                    require.append(field)
            for table, meta in inputs.items():
                if table.startswith("dim_") and table not in {
                    role["dimension"] for role in c["roles"].values()
                }:
                    label = table[4:] + "_name"
                    if label in meta["columns"] and label not in require and not SECRET.search(label):
                        require.append(label)
    upstream, tests = public_context(project, target, inputs)
    return dict(
        **c,
        interface=dict(
            fields=require,
            projection=mode,
            unambiguous_names=candidates,
            needs_mapping=[k for k in require if k not in candidates],
            observed_unique={t: keys for t, keys in unique.items() if keys},
            join_candidates=joins[:12],
            upstream=upstream,
            assertions=tests,
        ),
    )

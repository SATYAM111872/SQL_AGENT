"""Contract reconciliation for dbt models with incomplete documentation."""

import re
import json

import duckdb

from .repository import connect, quote

# Only aggregate parser outcomes leave DuckDB. Keep every compatible pattern.
FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y/%m/%d", "%d-%m-%Y", "%m-%d-%Y", "%Y%m%d")
STRICT = re.compile(
    r"\b(?:exact(?:ly)? (?:output|schema|columns?|fields?|projection)|"
    r"(?:only|just) (?:the )?(?:listed |following |documented |specified )?(?:columns?|fields?)|"
    r"(?:return|include|output|select|keep|project|emit|show) (?:only|just)|"
    r"omit|exclude\w*|drop|redact\w*|anonym\w*|whitelist|allowlist)\b",
    re.I,
)
SECRET = re.compile(r"password|credential|secret|token|api_?key|private_?key|ssn|credit_?card", re.I)


def stage_source(target, relations):
    """Match an entire normalized dbt name before falling back to an entity suffix."""
    if not target.startswith("stg_"):
        return None
    key = target[4:].casefold()
    for candidate in dict.fromkeys((key, key.split("__")[-1])):
        matches = [
            name
            for name in relations
            if name.rsplit(".", 1)[-1].casefold() in {candidate, "raw_" + candidate}
        ]
        if matches:
            return matches[0] if len(matches) == 1 else None
    return None


def date_formats(db, relations):
    """Profile only bounded prefixes of date-like string fields on physical inputs."""
    found = {}
    budget = 12
    with connect(db) as con:
        tables = {
            f"{s}.{t}": (s, t)
            for s, t in con.execute(
                "select schema_name,table_name from duckdb_tables() where not internal"
            ).fetchall()
        }
        for name, meta in relations.items():
            if name not in tables or not budget:
                continue
            fields = [
                k
                for k, v in meta["columns"].items()
                if v == "VARCHAR" and re.search(r"date|_day$", k, re.I) and not SECRET.search(k)
            ][:budget]
            if not fields:
                continue
            budget -= len(fields)
            source = ".".join(map(quote, tables[name]))
            for k in fields:
                tests = ", ".join(f"count(try_strptime(x,'{fmt}'))" for fmt in FORMATS)
                try:
                    row = con.execute(f"""select count(x), {tests} from (
                        select nullif(trim({quote(k)}),'') x from {source} limit 4096)""").fetchone()
                except duckdb.Error:
                    continue
                if row[0]:
                    options = [fmt for fmt, n in zip(FORMATS, row[1:], strict=True) if n == row[0]]
                    if options:
                        found[f"{name}.{k}"] = options
    return found


def reconcile(contract, schema, db):
    """Derive suggestions, keeping enforced contracts and explicit user restrictions authoritative."""
    hidden = {n.casefold() for n in contract["outputs"]}
    relations = {
        k: v for k, v in schema["relations"].items() if k.rsplit(".", 1)[-1].casefold() not in hidden
    }
    request = contract["request"]
    hints = {}
    for name, doc in contract["outputs"].items():
        if doc["enforced"] or STRICT.search(request):
            doc["projection_mode"] = "exact"
            for k in ("input_fields", "staging_input", "rename_hint"):
                doc.pop(k, None)
            continue
        source = stage_source(name, relations)
        if not source:
            continue
        fields = relations[source]["columns"]
        declared = doc["columns"]
        # A rename is not evidence of a partial projection. Require a width gap.
        if len(fields) <= len(declared) or any(SECRET.search(k) for k in fields):
            continue
        missing = [k for k in fields if k not in declared and not SECRET.search(k)]
        if not missing:
            continue
        doc["projection_mode"] = "partial"
        hints[name] = {
            "primary_input": source,
            "unmapped_inputs": missing,
            "input_width": len(fields),
            "documented_width": len(declared),
        }
    contract["evidence"] = {"staging": hints, "date_formats": date_formats(db, relations)}
    return contract


def guide(context, contract, limit):
    """Add format and projection evidence without displacing the objective or required aliases."""
    evidence = contract["evidence"]
    for name in evidence["staging"]:
        item = context["output_contract"][name]
        item["documented_subset"] = item.pop("exact_projection")
    rules = []
    if evidence["staging"]:
        rules.append(
            "For documented_subset treat documented names as required and the list as incomplete. Build a full source-to-output mapping before writing SQL. "
            "Carry each business field of the primary input once, even when absent from YAML. Keep identifiers, "
            "timestamps, names and measures. Apply described renames instead of duplicating fields. "
            "No extra fields from lookup tables unless needed for enrichment. Respect privacy restrictions, "
            "never expose credentials or private tokens. Omit ingestion metadata when used only to choose the latest row. "
            "When no cleaning is specified prefer a lossless projection with original names and types."
        )
    if evidence["date_formats"]:
        rules.append(
            "date_formats lists DuckDB patterns that parsed all sampled nonblank input values. "
            "For date conversions use strptime with the observed pattern and cast to DATE. Multiple patterns mean ambiguity, "
            "use the project's documented locale if known. Do not silently discard unparseable values."
        )
    for name, doc in contract["outputs"].items():
        if name.startswith("stg_"):
            rules.append(
                "Treat code fields and external identifiers as categorical, not arithmetic. "
                "If standardizing inferred CSV types prefer VARCHAR for classification codes and INTEGER for bounded "
                "whole-number event metrics. Follow explicit types first. Keep unchanged fields in their original types. "
                "When dbt portable casts are called for, type_int is INTEGER and type_numeric is DECIMAL(28,6)."
            )
        elif any(
            "date" in (k + " " + f["description"]).lower() or k.endswith("_days")
            for k, f in doc["columns"].items()
        ):
            rules.append(
                "Preserve calendar dates as DATE even after interval arithmetic. For calendar spans "
                "use integer days. Preserve upstream types when aggregating bounded day measures. "
                "Use isodow for ISO weekdays. Keep incomplete periods distinct from complete periods."
            )

    def fits():
        return len(json.dumps(context, default=str, ensure_ascii=False).encode()) <= limit

    for rule in dict.fromkeys(rules):
        old = context["requirements"]
        context["requirements"] = old + " " + rule
        if not fits():
            context["requirements"] = old
    for key in ("date_formats", "staging"):
        if evidence[key]:
            context[key] = evidence[key]
            if not fits():
                context.pop(key)
    return context

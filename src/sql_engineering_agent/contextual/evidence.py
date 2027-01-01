"""Extract evidence from public contracts and physical inputs. Never load the target SQL."""

import re
from collections import Counter

import duckdb

from ..contracts import rules
from ..grounding import FORMATS, SECRET, STRICT, date_formats
from ..repository import connect, document, inside, quote, read
from ..review.evidence import collect, paths

DOC = re.compile(r"""{{-?\s*doc\(\s*['"]([\w.-]+)['"]\s*\)\s*-?}}""")
CODE = re.compile(
    r"(?i)\b(select|from\s+main\.|union all|insert|update\s+\w+\s+set|with\s+\w+\s+as|create table|expected rows|sample output)\b|{{|{%|https?://|@|[|]"
)


def public_notes(root, target):
    """Limit README context to target-specific prose outside code, tables and URLs."""
    path = inside(root, root / "README.md")
    if not path.is_file() or path.stat().st_size > 100000:
        return []
    result = []
    fence = False
    for line in read(path).splitlines():
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
            continue
        if fence or line.startswith(("    ", "\t")) or len(line) > 480:
            continue
        if (
            re.search(r"(?<!\w)" + re.escape(target) + r"(?!\w)", line, re.I)
            and not CODE.search(line)
            and not SECRET.search(line)
        ):
            result.append(line.strip())
    return result[:4]


def json_fields(con, relation, field):
    # Only repeated, identifier-like keys from object columns. No object values.
    rows = con.execute(f"""with sample as (
        select try_cast({field} as json) as obj from {relation} limit 2048
    ), names as (
        select unnest(json_keys(obj)) as k from sample where json_type(obj)='OBJECT'
    )
    select k from names where regexp_full_match(k, '[A-Za-z_][A-Za-z_0-9]{{0,47}}')
    group by k having count(*) > 1 order by count(*) desc, k limit 40""").fetchall()
    return [k for (k,) in rows if not SECRET.search(k)]


def profile(db):
    """Return only counts, physical types and parser compatibility. No sampled values."""
    result = {}
    with connect(db) as con:
        for (name,) in con.execute("show tables").fetchall():
            relation = "main." + quote(name)
            columns = {
                r[0]: str(r[1])
                for r in con.execute("select * from " + relation + " limit 0").description
            }
            rows = con.execute("select count(*) from " + relation).fetchone()[0]
            counts = {}
            for k, typ in list(columns.items())[:80]:
                if SECRET.search(k):
                    continue
                field = quote(k)
                metrics = {"nulls": f"count(*)-count({field})"}
                if re.search(r"(?i)(id|key|code|status|type|state|flag|number)$", k):
                    metrics["distinct"] = f"count(distinct {field})"
                if typ == "VARCHAR":
                    metrics["untrimmed"] = f"count(*) filter(where {field}!=trim({field}))"
                    if re.search(r"(?i)(code|status|type|state|country|category)$", k):
                        metrics["distinct"] = f"count(distinct {field})"
                        metrics["distinct_after_lower_trim"] = f"count(distinct lower(trim({field})))"
                    if re.search(r"(?i)(date|time|_at$|_on$)", k):
                        metrics["invalid_time"] = f"count({field})-count(try_cast({field} as timestamp))"
                        for fmt in FORMATS:
                            metrics[fmt] = f"count(try_strptime(trim({field}),'{fmt}'))"
                try:
                    values = con.execute(
                        f"select {', '.join(metrics.values())} from {relation}"
                    ).fetchone()
                except duckdb.Error:
                    continue
                facts = {k: v for k, v in zip(metrics, values, strict=True) if v or k == "distinct"}
                if typ in ("JSON", "VARCHAR") and re.search("(?i)(json|payload|metadata|properties)", k):
                    try:
                        keys = json_fields(con, relation, field)
                        if keys:
                            facts["object_fields"] = keys
                    except duckdb.Error:
                        pass
                if facts:
                    counts[k] = facts
            result[name] = dict(rows=rows, columns=columns, counts=counts)
    formats = date_formats(db, {"main." + k: v for k, v in result.items()})
    return result, formats


def keys(root, target):
    result = []
    for p in paths(root, "models"):
        if p.suffix == ".sql":
            continue
        for m in document(p).get("models") or []:
            if m.get("name") != target:
                continue
            for test, opts in rules(m.get("data_tests") or m.get("tests")):
                if test.endswith("unique_combination_of_columns") and isinstance(opts, dict):
                    fields = opts.get("combination_of_columns")
                    if isinstance(fields, list) and all(isinstance(k, str) for k in fields):
                        result.append(dict(unique_together=fields))
            for c in m.get("columns") or []:
                for test, opts in rules(c.get("data_tests") or c.get("tests")):
                    if test == "relationships" and isinstance(opts, dict):
                        result.append(
                            dict(
                                column=c["name"],
                                related_to=str(opts.get("to", ""))[:100],
                                key=opts.get("field"),
                            )
                        )
    return result


def evidence(root, doc, db, objective):
    name = doc["name"]
    info = collect(root, name)
    inputs, formats = profile(db)
    required = sorted(info["consumers"].keys() - info["declared"].keys())
    exact = bool(info["enforced"] or STRICT.search(objective))
    if exact:
        required = []
    fields = {}
    for col in doc["columns"]:
        k = col["name"]
        meta = info["declared"].get(k, {})
        fields[k] = {key: v for key, v in dict(description=col.get("description"), **meta).items() if v}
    # Suggest attributes for a role-playing dimension joined through multiple foreign keys.
    roles = {}
    for name_in, table in inputs.items():
        suffixes = Counter(k.rpartition("_")[2] for k in table["columns"] if "_" in k)
        for k in table["columns"]:
            if "_" not in k or suffixes[k.rpartition("_")[2]] < 2:
                continue
            entity = k.rpartition("_")[2]
            if "dim_" + entity in inputs:
                roles[k] = dict(dimension="dim_" + entity, alias_prefix=k.rpartition("_")[0])
    return dict(
        model=name,
        objective=objective,
        description=doc["description"],
        published=fields,
        required_by_consumers=required,
        projection="exact" if exact else "documented_minimum",
        keys=keys(root, name),
        roles=roles,
        inputs=inputs,
        date_formats=formats,
        project_notes=public_notes(root, name),
    )

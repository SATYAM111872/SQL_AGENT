"""Inference-only output planning from user requests, dbt declarations and input metadata."""

import json
import re

from .repository import connect, document, inside, quote, read


def recover_metadata(root):
    """Repair only a malformed trailing refs block in the private workspace."""
    import yaml

    for path in (root / "models").rglob("*.yml"):
        text = read(path)
        if "\n  refs:\n" not in text:
            continue
        try:
            yaml.safe_load(text)
        except yaml.YAMLError:
            start, tail = text.rsplit("\n  refs:\n", 1)
            if not all(not line.strip() or line.startswith("    ") for line in tail.splitlines()):
                continue
            fixed = start + "\n    refs:\n" + "\n".join("  " + line for line in tail.splitlines()) + "\n"
            try:
                doc = yaml.safe_load(fixed)
            except yaml.YAMLError:
                continue
            if isinstance(doc, dict) and doc.get("models") and doc["models"][-1].get("refs"):
                path.write_text(fixed, encoding="utf8")


def words(text):
    return {w.rstrip("s") for w in re.findall("[a-z0-9]{3,}", text.lower())}


def rules(tests):
    for test in tests or []:
        if isinstance(test, str):
            yield test, {}
        elif isinstance(test, dict):
            for k, v in test.items():
                opts = v if isinstance(v, dict) else {}
                yield k, opts.get("arguments", opts)


def build_contract(root, repo, objective, schema=None):
    docs = repo["declarations"]
    tokens = words(objective)

    def relevance(name):
        doc = docs[name]
        return (
            100 * (name.lower() in objective.lower())
            + 4 * len(tokens & words(name))
            + 2 * len(tokens & words(doc["description"]))
            + len(tokens & words(" ".join(doc["columns"])))
            - 6 * name.startswith(("int_", "stg_"))
        )

    explicit = [n for n in docs if re.search(r"(?<!\w)" + re.escape(n) + r"(?!\w)", objective, re.I)]
    missing = [n for n in repo["missing"] if n in docs and docs[n]["columns"]]
    targets = explicit or missing or sorted(docs, key=relevance, reverse=True)[:1]
    if not targets:
        targets = [n for n in repo["missing"] if n in docs]
    outputs = {}
    for name in targets:
        info = docs[name]
        raw = document(inside(root, root / info["file"]))
        model = next(m for m in raw["models"] if m["name"] == name)
        columns = {}
        joins = []
        grain = []
        required = []
        for c in model.get("columns") or []:
            field = c["name"]
            columns[field] = {
                "description": str(c.get("description") or "")[:180],
                "type": c.get("data_type"),
                "alias": c.get("alias", field),
            }
            for kind, opt in rules(c.get("tests") or c.get("data_tests")):
                if kind == "unique":
                    grain.append([field])
                if kind == "not_null":
                    required.append(field)
                if kind == "relationships":
                    joins.append([field, opt.get("to"), opt.get("field")])
        for kind, opt in rules(model.get("tests") or model.get("data_tests")):
            if kind.endswith("unique_combination_of_columns") and opt.get("combination_of_columns"):
                grain.append(opt["combination_of_columns"])
        annotations = [objective, info["description"]] + [
            f"{k}: {v['description']}" for k, v in columns.items()
        ]

        def extract(pattern):
            return [s for s in annotations if re.search(pattern, s, re.I)][:10]

        config = model.get("config") or {}
        outputs[name] = dict(
            enforced=(config.get("contract") or {}).get("enforced") is True,
            projection_mode="exact",
            path=repo["models"].get(name, {}).get("path"),
            description=info["description"],
            columns=columns,
            unique_keys=grain,
            not_null=required,
            join_keys=joins,
            grain=extract(r"\b(each|per|grain|by|daily|monthly)\b"),
            filters=extract(r"\b(only|exclude\w*|where|filter\w*|within|including|after|before|when)\b"),
            aggregation=extract(
                r"\b(total\w*|sum\w*|average|count\w*|rolling|peak|number|aggregat\w*|minimum|maximum)\b"
            ),
            duplicates=extract(r"\b(unique|distinct|duplicate\w*|latest|earliest|first|last)\b"),
        )
    contract = dict(request=objective, outputs=outputs)
    if schema is not None:
        from .lineage import enrich

        enrich(root, repo, schema, contract)
    return contract


def plan_context(root, repo, schema, contract, data, aware, limit):
    targets = contract["outputs"]
    data = dict(data)
    data.pop("missing_models", None)
    data.pop("columns", None)
    # Do not use any target relation as its own schema oracle.
    hidden = {name.casefold() for name in targets}
    data["relations"] = {
        k: v for k, v in schema["relations"].items() if k.split(".")[-1].casefold() not in hidden
    }
    plan = {}
    for n, doc in targets.items():
        plan[n] = {k: v for k, v in doc.items() if k != "columns" and v}
        plan[n]["minimum_projection" if doc["projection_mode"] == "minimum" else "exact_projection"] = {
            k: [v["type"], v["description"]] for k, v in doc["columns"].items()
        }
    data["output_contract"] = plan
    data["requirements"] = (
        "Implement every output. Use each exact_projection key as a final alias once, in order, with the specified type when present. No helper columns or star in the final projection. For undocumented attributes follow the request and source conventions. Plan the grain first, reduce one-to-many inputs before joining, preserve unmatched rows where required, and explain filters, key choices, duplicate handling and aggregations. Preserve existing model logic when extending a file."
    )
    lineage_rules = ""
    if contract.get("inputs"):
        data["input_fields"] = dict(contract["inputs"])
        data["possible_joins"] = dict(contract["possible_joins"])
        lineage_rules = (
            " Use exact dbt calls from input_fields inside double braces. Seeds always use ref, never source. "
            "Projection columns are names exposed AFTER upstream renames. Join on those names, never on their raw predecessors. "
            "Shared keys are hints, not foreign key constraints. Preserve missing aggregates as NULL unless the task specifies a default. "
            "For minimum_projection the YAML lists only tested fields. Include every field from staging_input once, "
            "applying rename_hint and conventional aliases, keeping dates, foreign keys and measures. "
            "Use simple staging projections without joins or aggregation unless requested."
        )
        data["requirements"] += lineage_rules
    if aware:
        relevant = words(contract["request"] + " " + " ".join(targets))
        fields = {c for d in targets.values() for c in d["columns"]}

        def rank(n):
            cols = set(repo["declarations"].get(n, {}).get("columns", []))
            return (n in targets, len(relevant & words(n)), len(cols & fields))

        priority = sorted(repo["models"], key=rank, reverse=True)
        data["dependency_plan"] = {
            n: {
                "inputs": repo["upstream"].get(n, []),
                "downstream": repo["downstream"].get(n, [])[:6],
                "shared_keys": [
                    c
                    for c in repo["declarations"].get(n, {}).get("columns", [])
                    if c in fields and c.endswith("_id")
                ],
            }
            for n in priority[:15]
        }
        data["sql"] = {
            repo["models"][n]["path"]: read(inside(root, root / repo["models"][n]["path"]))[:3000]
            for n in priority[:9]
        }
        data["requirements"] += (
            " Use dependency_plan and existing SQL. Verify identifiers against source columns. Resolve all required missing upstream models in the same proposal. Shared keys are hints only. Avoid self references."
        )

    def size():
        return len(json.dumps(data, default=str, ensure_ascii=False).encode())

    if size() > limit and data.get("input_fields"):
        # Optional annotations must not evict SQL or input schema evidence.
        data.pop("input_fields")
        data.pop("possible_joins")
        data["requirements"] = data["requirements"].replace(lineage_rules, "")
        for d in plan.values():
            if "minimum_projection" in d:
                data["requirements"] += (
                    " Retain every staging_input field once, applying the documented aliases."
                )
            else:
                d.pop("projection_mode", None)
                d.pop("enforced", None)
    if size() > limit:
        for d in plan.values():
            if len(d.get("exact_projection", {})) > 50:
                d["exact_projection"] = {k: v[0] for k, v in d["exact_projection"].items()}
    if size() > limit:
        data["relations"] = {name: list(meta["columns"]) for name, meta in data["relations"].items()}
    if size() > limit and len(data.get("sql", {})) > 3:
        data["sql"] = {name: text[:1000] for name, text in data["sql"].items()}
    for key in (
        "possible_joins",
        "upstream",
        "sources",
        "relations",
        "input_fields",
        "sql",
        "dependency_plan",
        "package_models",
        "flags",
    ):
        while size() > limit and data.get(key):
            data[key].popitem()
    return data


def inspect_contract(project, database, objective, *, grounded=False):
    """Preview exactly the metadata used by generation in a disposable copy."""
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from .repository import Catalog, workspace, inspect_repo, project_root

    with TemporaryDirectory() as tmp:
        root = Path(tmp) / "project"
        db = workspace(project_root(project.resolve()), root, database.resolve())
        recover_metadata(root)
        schema = Catalog().load(db)
        contract = build_contract(root, inspect_repo(root, objective), objective, schema)
        if grounded:
            from .grounding import reconcile

            reconcile(contract, schema, db)
        return contract


def validate_outputs(db, contract, steps, project):
    issues = []
    ran = {
        n
        for s in steps
        if s["command"] == "run"
        for n, status in s["nodes"].items()
        if status == "success"
    }
    with connect(db) as con:
        for name, doc in contract["outputs"].items():
            if f"model.{project}.{name}" not in ran:
                issues.append(f"{name}: target was not materialized")
                continue
            found = con.execute(
                "select table_schema,table_name from information_schema.tables where lower(table_name)=lower(?)",
                [name],
            ).fetchall()
            if len(found) != 1:
                issues.append(f"{name}: missing or ambiguous relation")
                continue
            rel = ".".join(map(quote, found[0]))
            actual = {c[0]: str(c[1]) for c in con.execute(f"select * from {rel} limit 0").description}
            expected = doc["columns"]
            absent = sorted(expected.keys() - actual.keys())
            extra = sorted(actual.keys() - expected.keys())
            if absent:
                issues.append(f"{name}: missing {absent}")
            if doc.get("projection_mode") == "minimum" and len(actual) < len(doc["input_fields"]):
                issues.append(
                    f"{name}: staging projection has {len(actual)} fields for {len(doc['input_fields'])} inputs"
                )
            if doc.get("projection_mode") == "partial" and not extra:
                issues.append(f"{name}: only documented subset present, check missing source attributes")
            if extra and expected and doc.get("projection_mode") not in ("minimum", "partial"):
                issues.append(f"{name}: unexpected {extra}")
            for k, v in expected.items():
                typ = v["type"]
                if typ and k in actual:
                    import duckdb

                    try:
                        canonical = str(duckdb.sqltype(str(typ)))
                    except duckdb.Error:
                        continue
                    if actual[k] != canonical:
                        issues.append(f"{name}.{k}: expected {canonical}, got {actual[k]}")
            for k in doc["not_null"]:
                if (
                    k in actual
                    and con.execute(f"select 1 from {rel} where {quote(k)} is null limit 1").fetchone()
                ):
                    issues.append(f"{name}: null {k}")
            for key in doc["unique_keys"]:
                if key and set(key) <= actual.keys():
                    group = ", ".join(map(quote, key))
                    if con.execute(
                        f"select 1 from {rel} group by {group} having count(*)>1 limit 1"
                    ).fetchone():
                        issues.append(f"{name}: duplicate grain {key}")
    return issues

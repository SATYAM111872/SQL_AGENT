"""Resolve literal dbt dependencies without evaluating project Jinja."""

import re

import yaml
from jinja2 import Environment, TemplateSyntaxError, nodes

IDENTIFIER = re.compile(r"[\w-]+", re.ASCII)
PARSER = Environment(extensions=["jinja2.ext.do"])


def literal_calls(sql):
    try:
        tree = PARSER.parse(sql)
    except TemplateSyntaxError:
        # Unknown dbt tags can surround otherwise valid expressions.
        for expr in re.findall(r"{{.*?}}", sql, re.S):
            try:
                fragment = PARSER.parse(expr)
            except TemplateSyntaxError:
                continue
            yield from calls(fragment)
        return
    yield from calls(tree)


def calls(tree):
    for call in tree.find_all(nodes.Call):
        if isinstance(call.node, nodes.Name) and call.node.name in ("source", "ref", "var"):
            args = call.args[:1] if call.node.name == "var" else call.args
            if args and all(isinstance(a, nodes.Const) and isinstance(a.value, str) for a in args):
                yield call.node.name, tuple(a.value for a in args)


def variables(cfg):
    raw = cfg.get("vars") or {}
    scoped = raw.get(cfg["name"], {})
    return {
        **{k: v for k, v in raw.items() if not isinstance(v, dict)},
        **(scoped if isinstance(scoped, dict) else {}),
    }


def references(sql, variables):
    result = set()
    for kind, args in literal_calls(sql):
        if kind == "var":
            # Resolve configured ref aliases, without recursive interpolation.
            alias = variables.get(args[0])
            if isinstance(alias, str):
                result.update((k, a) for k, a in literal_calls(alias) if k != "var")
        else:
            result.add((kind, args))
    return sorted(result)


def project_index(root, cfg, inside, read):
    packages = {}
    macros = set()
    sources = {}
    seeds = set()
    installed = inside(root, root / "dbt_packages")
    for folder in [root, *sorted(installed.glob("*"))]:
        project = inside(root, folder / "dbt_project.yml")
        if not project.is_file():
            continue
        conf = cfg if folder == root else yaml.safe_load(read(project))
        name = conf["name"]
        models = set()
        for path in conf.get("seed-paths", ["seeds"]):
            for seed in inside(folder, folder / path).rglob("*.csv"):
                (seeds if folder == root else models).add(inside(folder, seed).stem)
        if folder == root:
            continue
        for path in conf.get("model-paths", ["models"]):
            for f in inside(folder, folder / path).rglob("*"):
                inside(folder, f)
                if f.suffix == ".sql":
                    models.add(f.stem)
                if f.suffix not in (".yml", ".yaml"):
                    continue
                try:
                    doc = yaml.safe_load(read(f)) or {}
                except yaml.YAMLError:
                    continue
                if not isinstance(doc, dict):
                    continue
                for s in doc.get("sources") or []:
                    for t in s.get("tables") or []:
                        sources[f"{s['name']}.{t['name']}"] = t.get("identifier", t["name"])
        packages[name] = sorted(models)
        for path in conf.get("macro-paths", ["macros"]):
            for f in inside(folder, folder / path).rglob("*.sql"):
                for macro in re.findall(r"{%-?\s*macro\s+(\w+)\s*\(", read(inside(folder, f))):
                    macros.add(name + "." + macro)
    return packages, sorted(seeds), sources, sorted(macros)


def resolve(kind, args, repo, local, strict=True):
    def reject(reason):
        if strict:
            from difflib import get_close_matches

            options = (
                repo["sources"]
                if kind == "source"
                else sorted(
                    set(local)
                    | set(repo["seeds"])
                    | {n for names in repo["package_models"].values() for n in names}
                )
            )
            nearby = get_close_matches(
                reason.split(".")[-1] if kind == "ref" else reason, options, n=4, cutoff=0.5
            )
            raise ValueError(
                "incorrect_ref: "
                + reason
                + ("; check these declared names: " + str(nearby) if nearby else "")
            )
        return ".".join(args)

    if kind == "source":
        if len(args) != 2:
            return reject("invalid source arity")
        key = ".".join(args)
        if key not in repo["sources"]:
            return reject(key)
        return key
    if len(args) not in (1, 2):
        return reject("invalid ref arity")
    model = args[-1]
    pkg = args[0] if len(args) == 2 else None
    if pkg in (None, repo["project"]) and (model in local or model in repo["seeds"]):
        return model
    matches = [k for k, v in repo["package_models"].items() if model in v and pkg in (None, k)]
    if len(matches) == 1:
        return matches[0] + "." + model
    if matches:
        return reject(f"ambiguous {model}, qualify with one of {matches}")
    return reject(".".join(args))


def assert_acyclic(edges, updated):
    done = set()

    def visit(node, path):
        if node in path:
            raise ValueError("incorrect_ref: cycle " + " -> ".join((*path, node)))
        if node in done:
            return
        for dep in edges.get(node, []):
            visit(dep, (*path, node))
        done.add(node)

    for node in sorted(updated):
        visit(node, ())


def bind_existing_inputs(root, db, repo, conf, connect, quote):
    """Supply undeclared, already referenced base tables as ephemeral refs.

    No generated proposal, YAML output declaration, view or package name can
    create a binding. Called only before generation on a disposable copy.
    """
    excluded = set(repo["models"]) | set(repo["declarations"]) | set(repo["seeds"])
    excluded.update(n for group in repo["package_models"].values() for n in group)

    # Package-scoped vars can refer directly to a raw input with no local SQL edge.
    def configured_refs(node):
        if isinstance(node, dict):
            for value in node.values():
                yield from configured_refs(value)
        elif isinstance(node, str):
            for kind, args in literal_calls(node):
                if kind == "ref" and len(args) == 1:
                    yield args[0]

    candidates = (
        set(repo["missing"]) | set(repo["documented_refs"]) | set(configured_refs(conf.get("vars")))
    ) - excluded

    # Physical identifiers are explicit project configuration, never inferred from a proposal.
    def declared_inputs(node):
        if not isinstance(node, dict):
            return
        for key, value in node.items():
            if (
                str(key).endswith("_identifier")
                and isinstance(value, str)
                and IDENTIFIER.fullmatch(value)
            ):
                yield value
            yield from declared_inputs(value)

    physical = set(declared_inputs(conf.get("vars"))) - excluded
    if not candidates and not physical:
        return []
    with connect(db) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "select table_name from duckdb_tables() where schema_name='main' and not internal"
            ).fetchall()
        }
    names = sorted(n for n in candidates & tables if IDENTIFIER.fullmatch(n))
    aliases = sorted(n for n in physical & tables if "main." + n not in repo["sources"])
    if aliases:
        dest = root / "models" / "_agent_inputs" / "physical.yml"
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("x", encoding="utf8") as f:
            yaml.safe_dump(
                {
                    "version": 2,
                    "sources": [
                        {"name": "main", "schema": "main", "tables": [{"name": n} for n in aliases]}
                    ],
                },
                f,
            )
    for name in names:
        dest = root / "models" / "_agent_inputs" / (name + ".sql")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("x", encoding="utf8") as f:
            f.write(
                "{{ config(materialized='ephemeral') }}\nselect * from \"main\"." + quote(name) + "\n"
            )
    return names

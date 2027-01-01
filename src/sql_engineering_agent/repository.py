"""Read project metadata, rank the prompt context and stage isolated dbt workspaces."""

import json
import re
import shutil

import duckdb
import yaml

from .compat import prepare
from .dependencies import bind_existing_inputs, project_index, references, resolve, variables

MATERIALIZED = re.compile(r"""materialized\s*=\s*['"](\w+)""")
SAFE = re.compile(r"[\w-]+", re.ASCII)


def read(path):
    return path.read_text(encoding="utf-8-sig", errors="replace")


def document(path):
    return yaml.safe_load(read(path)) or {}


def project_root(path):
    if (path / "dbt_project.yml").is_file():
        return path
    found = [p.parent for p in path.rglob("dbt_project.yml") if "dbt_packages" not in p.parts]
    if len(found) != 1:
        raise ValueError("Expected one dbt project")
    return found[0]


def inside(root, path):
    if (
        not path.resolve().is_relative_to(root.resolve())
        or path.is_symlink()
        or getattr(path, "is_junction", lambda: False)()
    ):
        raise ValueError("unsafe_path")
    return path


def without_seed_hooks(value):
    # Only seeds use this subtree. We never execute seed jobs.
    if isinstance(value, dict):
        return {
            k: without_seed_hooks(v)
            for k, v in value.items()
            if str(k).lstrip("+").replace("_", "-").lower() not in {"pre-hook", "post-hook"}
        }
    if isinstance(value, list):
        return [without_seed_hooks(x) for x in value]
    return value


def check_project_file(file, text):
    if file.suffix in (".yml", ".yaml"):
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError:
            check_content(text)
            return

        def inspect(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    check_content(str(key) + ":")
                    if (
                        key == "description"
                        and isinstance(child, str)
                        and not any(tag in child for tag in ("{{", "{%", "{#"))
                    ):
                        continue
                    inspect(child)
            elif isinstance(value, list):
                for child in value:
                    inspect(child)
            elif isinstance(value, str):
                check_content(value)

        inspect(doc)
    else:
        check_content(text)


def workspace(source, dest, db):
    """Copy only project files. Ignore original credentials, generated code and hooks."""
    dest.mkdir(parents=True, exist_ok=False)
    conf = document(inside(source, source / "dbt_project.yml"))
    allowed = {
        "name",
        "version",
        "config-version",
        "models",
        "vars",
        "dispatch",
        "quoting",
        "seeds",
        "require-dbt-version",
    }
    conf = {k: v for k, v in conf.items() if k in allowed}
    if "seeds" in conf:
        conf["seeds"] = without_seed_hooks(conf["seeds"])
    conf.update(profile="agent")
    if not SAFE.fullmatch(conf["name"]) or not re.fullmatch(r"[\w-]+\.duckdb", db.name):
        raise ValueError("unsafe_project")
    for folder in ("models", "macros", "tests", "dbt_packages", "seeds", "snapshots"):
        root = inside(source, source / folder)
        if not root.exists():
            continue
        for f in root.rglob("*"):
            inside(source, f)
            if not f.is_file() or f.suffix.lower() not in (".sql", ".md", ".csv", ".yml", ".yaml"):
                continue
            rel = f.relative_to(source)
            if any(
                p.startswith(".")
                or p in ("target", "logs", "integration_tests", "evaluation_suite", "gold")
                for p in rel.parts
            ):
                continue
            if folder == "dbt_packages" and (
                "profiles" in f.name or (f.suffix == ".md" and not re.search(r"{%-?\s*docs\s+", read(f)))
            ):
                continue
            if f.name in ("profiles.yml", "packages.yml", "dependencies.yml", "package-lock.yml"):
                continue
            if f.suffix in (".sql", ".yml", ".yaml", ".md"):
                check_project_file(f, read(f))
            target = inside(dest, dest / rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, target)
    prepare(dest)
    check_content(yaml.safe_dump(conf))
    (dest / "dbt_project.yml").write_text(yaml.safe_dump(conf, sort_keys=False), encoding="utf8")
    output = {
        "type": "duckdb",
        "path": "./" + db.name,
        "schema": "main",
        "threads": 2,
        "config_options": {
            "enable_external_access": False,
            "autoinstall_known_extensions": False,
            "autoload_known_extensions": False,
            "threads": 2,
            "memory_limit": "2GB",
        },
    }
    (dest / "profiles.yml").write_text(
        yaml.safe_dump({"agent": {"target": "dev", "outputs": {"dev": output}}})
    )
    shutil.copyfile(inside(source, db) if db.is_relative_to(source) else db, dest / db.name)
    repo = inspect_repo(dest)
    bind_existing_inputs(dest, dest / db.name, repo, conf, connect, quote)
    return dest / db.name


def check_content(text):
    if re.search(
        r"(?i)(?:\b(?:env_var|modules\.\w+\.os|__import__|load_extension|read_blob|read_text|read_csv_auto|read_parquet|write_file|system)\s*\(|\b(?:pre|post)[_-]hook\s*[:=]|\b(?:attach|copy|install|export database)\s+['\"]) ",
        text,
        re.X,
    ):
        raise ValueError("unsafe_project")


def inspect_repo(root, objective=""):
    root = project_root(root)
    cfg = document(inside(root, root / "dbt_project.yml"))
    models = {}
    graph = {}
    docs = {}
    packages, seeds, sources, package_macros = project_index(root, cfg, inside, read)
    aliases = variables(cfg)
    documented_refs = set()
    index = dict(project=cfg["name"], package_models=packages, seeds=seeds, sources=sources)
    tests = []
    macros = []
    warnings = []
    for folder in ("models", "macros", "tests"):
        for f in sorted(inside(root, root / folder).rglob("*")):
            if not inside(root, f).is_file():
                continue
            rel = f.relative_to(root).as_posix()
            if f.suffix == ".sql":
                if folder == "macros":
                    macros.append(rel)
                elif folder == "tests":
                    tests.append(rel)
                else:
                    sql = read(f)
                    mat = MATERIALIZED.search(sql)
                    models[f.stem] = {
                        "path": rel,
                        "materialized": mat[1]
                        if mat
                        else (cfg.get("models") or {}).get("+materialized", "inherited"),
                    }
                    graph[f.stem] = references(sql, aliases)
            elif f.suffix in (".yml", ".yaml"):
                try:
                    doc = document(f)
                except yaml.YAMLError:
                    warnings.append(rel)
                    continue
                for s in doc.get("sources") or []:
                    for t in s.get("tables") or []:
                        sources[f"{s['name']}.{t['name']}"] = t.get("identifier", t["name"])
                for m in doc.get("models") or []:
                    for item in m.get("refs") or []:
                        ref = item.get("name") if isinstance(item, dict) else item
                        if isinstance(ref, str) and SAFE.fullmatch(ref):
                            documented_refs.add(ref)
                    columns = m.get("columns") or []
                    docs[m["name"]] = {
                        "file": rel,
                        "description": str(m.get("description", ""))[:500],
                        "columns": [c["name"] for c in columns],
                        "tests": {
                            c["name"]: c.get("tests", c.get("data_tests"))
                            for c in columns
                            if c.get("tests") or c.get("data_tests")
                        },
                    }
    graph = {
        n: sorted({resolve(k, a, index, models, False) for k, a in refs}) for n, refs in graph.items()
    }
    manifest = root / "target/manifest.json"
    if manifest.is_file():
        data = json.loads(read(inside(root, manifest)))
        for node in data["nodes"].values():
            if node["resource_type"] == "model" and node["package_name"] == cfg["name"]:
                deps = []
                for uid in node["depends_on"]["nodes"]:
                    kind, package, name = uid.split(".", 2)
                    if kind == "model" and package != cfg["name"]:
                        name = package + "." + name
                    deps.append(name)
                graph[node["name"]] = sorted(deps)
                if node["name"] in models:
                    models[node["name"]]["materialized"] = node["config"]["materialized"]
    missing = sorted(
        (set(docs) | {x for deps in graph.values() for x in deps if "." not in x})
        - models.keys()
        - set(seeds)
    )
    downstream = {
        n: [k for k, v in graph.items() if n in v]
        for n in sorted(
            set(graph) | set(missing) | set(sources) | {dep for deps in graph.values() for dep in deps}
        )
    }
    words = set(re.findall(r"[a-z]{4,}", objective.lower()))

    def rank(n):
        return (-sum(w in (n + " " + docs.get(n, {}).get("description", "")).lower() for w in words), n)

    var_calls = {
        key: references(value, {})
        for key, value in aliases.items()
        if isinstance(value, str)
        and re.fullmatch(
            r"\s*{{\s*(?:source|ref)\s*\(\s*['\"][\w-]+['\"](?:\s*,\s*['\"][\w-]+['\"])?\s*\)\s*}}\s*",
            value,
        )
    }
    return dict(
        project=cfg["name"],
        models=models,
        sources=sources,
        upstream=graph,
        downstream=downstream,
        missing=missing,
        declarations=docs,
        tests=tests,
        macros=macros,
        warnings=warnings,
        ranked=sorted(models, key=rank),
        packages=sorted(packages),
        package_models=packages,
        package_macros=package_macros,
        seeds=seeds,
        documented_refs=sorted(documented_refs),
        input_bindings=sorted(
            n for n, m in models.items() if m["path"].startswith("models/_agent_inputs/")
        ),
        var_refs={k: [".".join(a) for _, a in refs] for k, refs in var_calls.items()},
        var_calls=var_calls,
        flags={k: v for k, v in aliases.items() if type(v) is bool},
    )


def context(root, repo, schema, variant, extra=False):
    if variant == "v0":
        return {"files": [m["path"] for m in repo["models"].values()]}
    names = repo["missing"] + repo["ranked"]
    snippets = {}
    remaining = 32000 if extra else 19000
    for n in repo["ranked"]:
        if remaining <= 0:
            break
        path = repo["models"][n]["path"]
        snippets[path] = read(root / path)[: min(remaining, 3000)]
        remaining -= len(snippets[path])
    return {
        "missing_models": {n: repo["declarations"].get(n) for n in repo["missing"]},
        "sources": dict(repo["sources"]),
        "macros": repo["macros"][:60],
        "packages": repo["packages"],
        "package_models": repo["package_models"],
        "seeds": repo["seeds"],
        "var_refs": repo["var_refs"],
        "flags": repo["flags"],
        "relations": schema["relations"],
        "models": repo["models"],
        "upstream": repo["upstream"],
        "columns": {n: repo["declarations"][n]["columns"] for n in names if n in repo["declarations"]},
        "sql": snippets,
    }


def quote(s):
    return '"' + s.replace('"', '""') + '"'


def connect(db):
    return duckdb.connect(
        str(db), read_only=True, config={"enable_external_access": "false", "threads": 2}
    )


class Catalog:
    def __init__(self):
        self.cache = {}
        self.hits = 0

    def clear(self):
        self.cache.clear()

    def load(self, db, sample=0):
        key = (db.resolve(), db.stat().st_mtime_ns, sample)
        if key in self.cache:
            self.hits += 1
            return self.cache[key]
        result = {}
        inferred = {}
        with connect(db) as con:
            schemas = [
                r[0]
                for r in con.execute("select schema_name from information_schema.schemata").fetchall()
            ]
            for s, t, c, typ in con.execute(
                "select table_schema,table_name,column_name,data_type from information_schema.columns order by 1,2,ordinal_position limit 6000"
            ).fetchall():
                name = s + "." + t
                table = result.setdefault(name, {"columns": {}})
                table["columns"][c] = typ
                if c.lower().endswith("_id"):
                    inferred.setdefault(c, []).append(name)
            for s, t, count in con.execute(
                "select schema_name,table_name,estimated_size from duckdb_tables()"
            ).fetchall():
                if s + "." + t in result:
                    result[s + "." + t]["estimated_rows"] = count
            constraints = con.execute(
                "select schema_name,table_name,constraint_type,constraint_column_names from duckdb_constraints() limit 300"
            ).fetchall()
            if sample > 0:
                for s, t in con.execute(
                    "select schema_name,table_name from duckdb_tables() limit 3"
                ).fetchall():
                    if s + "." + t in result:
                        result[s + "." + t]["sample"] = [
                            str(r)[:256]
                            for r in con.execute(
                                f"select * from {quote(s)}.{quote(t)} limit {min(3, int(sample))}"
                            ).fetchall()
                        ]
        self.cache[key] = dict(
            schemas=schemas,
            relations=result,
            constraints=constraints,
            uncertain_joins={k: v for k, v in inferred.items() if len(v) > 1},
        )
        return self.cache[key]

"""Small DuckDB equivalents used only when dbt_utils is entirely absent."""

import re
import yaml

SQL = """
{% macro type_string() %}varchar{% endmacro %}
{% macro key_sql(fields, fallback) -%}
md5(concat(
{% for field in fields %}
coalesce(cast({{field}} as varchar), '{{fallback}}'){% if not loop.last %}, '-', {% endif %}
{% endfor %}
))
{%- endmacro %}
{% macro surrogate_key(field_list) %}{{ dbt_utils.key_sql(field_list, '') }}{% endmacro %}
{% macro generate_surrogate_key(field_list) %}{{ dbt_utils.key_sql(field_list, '_dbt_utils_surrogate_key_null_') }}{% endmacro %}
{% macro star(from, except=[]) %}
{% if execute %}
{% set names = [] %}
{% for col in adapter.get_columns_in_relation(from) if col.name|lower not in except|map('lower')|list %}
{% do names.append(adapter.quote(col.name)) %}
{% endfor %}
{{ return(names|join(', ')) }}
{% else %}*{% endif %}
{% endmacro %}
{% test expression_is_true(model, expression, column_name=None) %}
select * from {{model}} where not ({% if column_name %}{{column_name}} {% endif %}{{expression}})
{% endtest %}
{% test unique_combination_of_columns(model, combination_of_columns) %}
select {{ combination_of_columns|join(', ') }} from {{model}}
group by {{ combination_of_columns|join(', ') }} having count(*) > 1
{% endtest %}
"""


GENERIC = {
    "length": """
{% test length(model,column_name,len) %}
select * from {{model}} where length(cast({{column_name}} as varchar)) <> {{len}}
{% endtest %}
""",
    "accepted_range": """
{% test accepted_range(model,column_name,min_value=None,max_value=None,inclusive=True) %}
{% if min_value is none and max_value is none %}{{ exceptions.raise_compiler_error('missing bounds') }}{% endif %}
select * from {{model}} where false
{% if min_value is not none %} or {{column_name}} {{ '<' if inclusive else '<=' }} {{min_value}} {% endif %}
{% if max_value is not none %} or {{column_name}} {{ '>' if inclusive else '>=' }} {{max_value}} {% endif %}
{% endtest %}
""",
}


def prepare(root):
    models = root / "models"
    local = set()
    docs = []
    need_utils = False
    requested = set()
    for base in (models, root / "macros"):
        for path in base.rglob("*"):
            if path.suffix not in (".yml", ".yaml", ".sql") or not path.is_file():
                continue
            text = path.read_text(encoding="utf-8-sig")
            need_utils |= "dbt_utils." in text
            if path.suffix in (".yaml", ".yml"):
                requested.update(re.findall(r"(?m)^\s*-\s*(length|accepted_range)\s*:", text))
            if path.suffix == ".sql" or "sources:" not in text:
                continue
            try:
                doc = yaml.safe_load(text)
            except yaml.YAMLError:
                continue
            if not isinstance(doc, dict):
                continue
            for source in doc.get("sources") or []:
                if (
                    source.get("name") == "main"
                    and source.get("schema", "main") == "main"
                    and not source.get("database")
                ):
                    local.update(t["name"] for t in source.get("tables", []))
            docs.append((path, doc))
    # Prefer the local definition over an obsolete warehouse mapping only
    # when the latter carries no tests or other operational metadata.
    for path, doc in docs:
        changed = False
        for source in doc.get("sources") or []:
            if (
                source.get("name") != "main"
                or not source.get("database")
                or set(source) - {"name", "database", "schema", "tables", "description"}
            ):
                continue
            keep = [
                t for t in source["tables"] if t["name"] not in local or set(t) - {"name", "description"}
            ]
            if len(keep) != len(source["tables"]):
                source["tables"] = keep
                changed = True
        if changed:
            doc["sources"] = [s for s in doc["sources"] if s.get("tables")]
            path.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf8")
    if requested:
        for f in root.rglob("*.sql"):
            requested.difference_update(
                re.findall(r"{%-?\s*(?:test\s+|macro\s+test_)(\w+)", f.read_text(encoding="utf-8-sig"))
            )
        if requested:
            target = root / "macros" / "_agent_generic_tests.sql"
            target.parent.mkdir(exist_ok=True)
            with target.open("x", encoding="utf8") as fh:
                fh.write("".join(GENERIC[k] for k in sorted(requested)))
    package = root / "dbt_packages" / "dbt_utils"
    if (
        need_utils
        and not package.exists()
        and not any(
            (yaml.safe_load(p.read_text(encoding="utf8")) or {}).get("name") == "dbt_utils"
            for p in package.parent.glob("*/dbt_project.yml")
        )
    ):
        (package / "macros").mkdir(parents=True)
        (package / "dbt_project.yml").write_text("name: dbt_utils\nversion: '1.0'\nconfig-version: 2\n")
        (package / "macros" / "compat.sql").write_text(SQL, encoding="utf8")

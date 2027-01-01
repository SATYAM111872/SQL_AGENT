"""A declarative subset of dbt Jinja. No expression is evaluated with Python."""

import re

from jinja2 import TemplateSyntaxError, nodes

from .dependencies import IDENTIFIER, PARSER

MACROS = {
    "dbt_utils.group_by",
    "dbt_utils.surrogate_key",
    "dbt_utils.generate_surrogate_key",
    "dbt_utils.union_relations",
    "fivetran_utils.string_agg",
}


def require(ok):
    if not ok:
        raise ValueError("unsafe_sql: unsupported template or macro arguments")


def template_sql(sql, repo=None):
    repo = repo or {}
    refs = set()
    used_vars = set()

    def name(node):
        if isinstance(node, nodes.Name):
            return node.name
        if isinstance(node, nodes.Getattr) and isinstance(node.node, nodes.Name):
            return node.node.name + "." + node.attr
        require(False)

    def parameters(call):
        require(isinstance(call, nodes.Call) and not call.dyn_args and not call.dyn_kwargs)
        return name(call.node), call.args, {kw.key: kw.value for kw in call.kwargs}

    def literal(node):
        require(isinstance(node, nodes.Const))
        return node.value

    def var(call, flag):
        kind, args, kw = parameters(call)
        require(kind == "var" and not kw and 1 <= len(args) <= 2)
        key = literal(args[0])
        require(isinstance(key, str) and IDENTIFIER.fullmatch(key))
        if flag:
            default = literal(args[1]) if len(args) == 2 else None
            value = repo.get("flags", {}).get(key, default)
            require(type(value) is bool and (len(args) == 1 or type(default) is bool))
            return value
        require(len(args) == 1 and repo.get("var_refs", {}).get(key))
        used_vars.add(key)
        return "dbt_relation"

    def expression(call):
        kind, args, kw = parameters(call)
        if kind in ("ref", "source"):
            names = tuple(literal(x) for x in args)
            require(
                not kw
                and len(names) in ((1, 2) if kind == "ref" else (2,))
                and all(isinstance(x, str) and IDENTIFIER.fullmatch(x) for x in names)
            )
            refs.add((kind, names))
            return "dbt_relation"
        if kind == "config":
            require(
                not args
                and "materialized" in kw
                and not set(kw) - {"materialized", "alias", "schema"}
                and all(
                    isinstance(literal(kw[k]), str) and IDENTIFIER.fullmatch(literal(kw[k]))
                    for k in kw
                    if k != "materialized"
                )
                and literal(kw["materialized"]) in ("view", "table", "ephemeral")
            )
            return ""
        if kind == "var":
            return var(call, False)
        require(kind in MACROS and kind in repo.get("package_macros", []))
        if kind == "dbt_utils.group_by":
            require((len(args) == 1 and not kw) or (not args and set(kw) == {"n"}))
            n = literal(args[0] if args else kw["n"])
            require(type(n) is int and 1 <= n <= 100)
            return "group by " + ",".join(map(str, range(1, n + 1)))
        if kind == "dbt_utils.union_relations":
            require(not args and set(kw) == {"relations"} and isinstance(kw["relations"], nodes.List))
            require(1 <= len(kw["relations"].items) <= 50)
            for item in kw["relations"].items:
                require(parameters(item)[0] in ("ref", "source") and expression(item) == "dbt_relation")
            return "select * from dbt_relation"
        if kind == "fivetran_utils.string_agg":
            require(
                not kw
                and len(args) == 2
                and isinstance(literal(args[0]), str)
                and IDENTIFIER.fullmatch(literal(args[0]))
                and literal(args[1]) in ("','", "', '", "'|'")
            )
            return "string_agg(dbt_column, ',')"
        require((len(args) == 1 and not kw) or (not args and set(kw) == {"field_list"}))
        fields = args[0] if args else kw["field_list"]
        require(isinstance(fields, nodes.List) and 1 <= len(fields.items) <= 100)
        for f in fields.items:
            field = literal(f)
            require(isinstance(field, str) and re.fullmatch(r"\w+(\.\w+)?", field, re.ASCII))
        return "dbt_surrogate_key"

    def render(block):
        result = []
        for node in block:
            if isinstance(node, nodes.Output):
                for part in node.nodes:
                    result.append(
                        part.data if isinstance(part, nodes.TemplateData) else expression(part)
                    )
            elif isinstance(node, nodes.If):
                require(not node.elif_)
                negate = isinstance(node.test, nodes.Not)
                condition = var(node.test.node if negate else node.test, True)
                # Validate the inactive branch too, but resolve its dependencies only when active.
                before = refs.copy(), used_vars.copy()
                active, inactive = (
                    (node.body, node.else_) if condition != negate else (node.else_, node.body)
                )
                render(inactive)
                refs.intersection_update(before[0])
                used_vars.intersection_update(before[1])
                result.append(render(active))
            else:
                require(False)
        return "".join(result)

    try:
        require(not re.search(r"{%-?\s*(raw|endraw)\b", sql))
        rendered = render(PARSER.parse(sql).body)
    except TemplateSyntaxError as exc:
        raise ValueError("syntax: invalid Jinja") from exc
    return rendered, refs, used_vars

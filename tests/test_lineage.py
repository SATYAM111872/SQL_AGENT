import json

import duckdb
import pytest

from sql_engineering_agent.cli import main
from sql_engineering_agent.contracts import build_contract, plan_context, validate_outputs
from sql_engineering_agent.lineage import projection
from sql_engineering_agent.repository import Catalog, inspect_repo


@pytest.mark.parametrize(
    ("sql", "columns"),
    [
        (
            "select user_id as account_id, y, sum(z) as total from t group by 1,2",
            ["account_id", "y", "total"],
        ),
        (
            "with a as (select * from {{ ref('x') }}), b as (select id as invoice_id, total from a) select * from b",
            ["invoice_id", "total"],
        ),
        ("select * from a join b using(id)", []),
        ("select id, a as id from source", []),
        ("with a as (select * from a) select * from a", []),
        ("with a(i) as (select j from b) select * from a", []),
        ("select * from {{ unknown_macro() }}", []),
        ("select id, count(*) from t group by 1", []),
    ],
)
def test_projection(sql, columns):
    assert projection(sql, {}) == columns


@pytest.fixture
def invoices(tmp_path):
    (tmp_path / "dbt_project.yml").write_text("name: billing")
    (tmp_path / "models").mkdir()
    (tmp_path / "seeds").mkdir()
    (tmp_path / "seeds/raw_invoices.csv").write_text("id,buyer_id,amount\n1,2,3\n")
    (tmp_path / "models/schema.yml").write_text("""version: 2
models:
  - name: stg_invoices
    columns:
      - name: invoice_id
        tests: [unique, not_null]
""")
    for model in ["customer", "account"]:
        (tmp_path / f"models/{model}.sql").write_text(
            "select identity as buyer_id from {{ref('raw_invoices')}}"
        )
    db = tmp_path / "billing.duckdb"
    with duckdb.connect(str(db)) as c:
        c.execute("create table raw_invoices(id integer, buyer_id int, amount int)")
        c.execute("create table stg_invoices(secret_target_field varchar)")
    return tmp_path, db


def test_inspect_offline(invoices, capsys):
    root, db = invoices
    original = db.read_bytes()
    main(
        ["contract", "--project", str(root), "--database", str(db), "--objective", "Create stg_invoices"]
    )
    output = capsys.readouterr().out
    assert "secret_target_field" not in output
    plan = json.loads(output)
    target = plan["outputs"]["stg_invoices"]
    assert target["staging_input"] == "ref('raw_invoices')"
    assert target["rename_hint"] == {"id": "invoice_id"}
    assert target["input_fields"] == ["id", "buyer_id", "amount"]
    assert plan["inputs"]["ref('account')"]["columns"] == ["buyer_id"]
    assert "ref('customer')" in plan["possible_joins"]["buyer_id"]
    assert db.read_bytes() == original


@pytest.mark.parametrize("guard", ["ambiguous", "enforced", "subset"])
def test_skip_guess(invoices, guard):
    root, db = invoices
    request = "Build stg_invoices"
    path = root / "models/schema.yml"
    if guard == "ambiguous":
        with duckdb.connect(str(db)) as c:
            c.execute("create schema alt; create table alt.raw_invoices(id int)")
    if guard == "enforced":
        path.write_text(
            path.read_text().replace(
                "    columns:", "    config: {contract: {enforced: true}}\n    columns:"
            )
        )
    if guard == "subset":
        request += " only listed columns"
    doc = build_contract(root, inspect_repo(root), request, Catalog().load(db))["outputs"][
        "stg_invoices"
    ]
    assert doc["projection_mode"] == "exact"
    assert "staging_input" not in doc


def test_incomplete_staging_projection(invoices):
    root, db = invoices
    repo = inspect_repo(root)
    schema = Catalog().load(db)
    contract = build_contract(root, repo, "Build stg_invoices", schema)
    schema["relations"]["main.STG_INVOICES"] = {"columns": {"secret_target_field": "varchar"}}
    context = plan_context(root, repo, schema, contract, {}, False, 20000)
    assert "minimum_projection" in context["output_contract"]["stg_invoices"]
    assert "secret_target_field" not in json.dumps(context)
    steps = [dict(command="run", nodes={"model.billing.stg_invoices": "success"})]
    with duckdb.connect(str(db)) as c:
        c.execute("create or replace table stg_invoices as select id as invoice_id from raw_invoices")
    assert any(
        "staging projection" in issue for issue in validate_outputs(db, contract, steps, "billing")
    )
    with duckdb.connect(str(db)) as c:
        c.execute(
            "create or replace table stg_invoices as select id as invoice_id, buyer_id, amount from raw_invoices"
        )
    assert validate_outputs(db, contract, steps, "billing") == []


def test_source_map_never_displaces_original_sql(invoices):
    root, db = invoices
    repo = inspect_repo(root)
    schema = Catalog().load(db)
    contract = build_contract(root, repo, "Build stg_invoices", schema)
    data = {"sql": {"models/customer.sql": "select 1"}}
    enlarged = plan_context(root, repo, schema, contract, data, False, 30000)
    assert enlarged["input_fields"]
    capped = plan_context(root, repo, schema, contract, data, False, len(json.dumps(enlarged)) - 1)
    assert "input_fields" not in capped
    assert capped["sql"] == {"models/customer.sql": "select 1"}
    assert "minimum_projection" in capped["output_contract"]["stg_invoices"]
    assert "staging_input" in capped["requirements"]


def test_declared_source_uses_logical_name(invoices):
    root, db = invoices
    (root / "models/sources.yml").write_text(
        "sources: [{name: sales, tables: [{name: invoices, identifier: billing_records}]}]"
    )
    (root / "seeds/raw_invoices.csv").rename(root / "seeds/other.csv")
    with duckdb.connect(str(db)) as c:
        c.execute("alter table raw_invoices rename to billing_records")
    plan = build_contract(root, inspect_repo(root), "Build stg_invoices", Catalog().load(db))
    assert plan["outputs"]["stg_invoices"]["staging_input"] == "source('sales','invoices')"

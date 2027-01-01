import pytest
import duckdb

from sql_engineering_agent.semantics.currency import monetary, conventions, example_types, advise


@pytest.mark.parametrize(
    "name,doc,expected",
    [
        ("amount", "", True),
        ("unit_price", "", True),
        ("fee_cents", "", False),
        ("tax_rate", "Tax amount", False),
        ("order_id", "Total amount", False),
        ("unit", "Value in USD", True),
        ("discount", "Amount in cents", False),
        ("average_cost", "", True),
        ("average_score", "", False),
    ],
)
def test_monetary_roles(name, doc, expected):
    assert monetary(name, doc) == expected


def test_only_literal_project_casts():
    assert conventions(
        "select price::decimal(13,2) as retail_price, tax::decimal(5,4) as tax_rate from {{ ref('orders') }}"
    ) == {"DECIMAL(13,2)"}
    assert not conventions("select {{ var('price') }} as price")
    assert not conventions("select (")
    assert not conventions("delete from t")
    assert not conventions("select 4.25 as price")


def test_require_unique_evidence_and_prioritize_yaml(tmp_path):
    project = tmp_path / "shop"
    models = project / "models"
    models.mkdir(parents=True)
    schema = """models:
- name: sales
  columns:
  - name: total_price
  - name: fee
    data_type: DOUBLE
"""
    (models / "schema.yml").write_text(schema)
    (models / "sales.sql").write_text("select amount::decimal(7,2) as amount")
    (models / "sibling.sql").write_text("select amount::decimal(14,2) as amount")
    task = tmp_path / "task"
    (task / "project/models").mkdir(parents=True)
    (task / "project/models/schema.yml").write_text(schema)
    with duckdb.connect(str(task / "inputs.duckdb")) as c:
        c.execute("create table raw_orders as select 1::decimal(11,2) as amount")
    assert advise(project, task, "sales", []) == ({"total_price": "DECIMAL(11,2)"}, ["DECIMAL(11,2)"])
    assert advise(project, task, "sales", ["sibling"])[0] == {}
    for example in ("sales", "SALES", "../path", "absent"):
        with pytest.raises(ValueError):
            example_types(project, "sales", [example])


def test_preserve_existing_decimals_and_aggregate_precision():
    from sql_engineering_agent.semantics.currency import eligible

    assert eligible("stg_payments", "DOUBLE")
    assert not eligible("stg_payments", "DECIMAL(38,2)")
    assert not eligible("fct_revenue", "DOUBLE")
    assert not eligible("stg_payments", "BIGINT")


def test_currency_cli_with_local_example(tmp_path, monkeypatch):
    import json
    from sql_engineering_agent.agent import load
    from sql_engineering_agent.planning import __main__ as cli
    from sql_engineering_agent.provider import Config

    project = tmp_path / "shop"
    models = project / "models"
    models.mkdir(parents=True)
    (project / "dbt_project.yml").write_text("name: shop")
    (models / "schema.yml").write_text(
        "version: 2\nmodels: [{name: stg_orders, columns: [{name: amount}]}]"
    )
    (models / "sibling.sql").write_text("select cost::decimal(12,2) as supply_cost from raw_supply")
    db = tmp_path / "data.duckdb"
    with duckdb.connect(str(db)) as con:
        con.execute("create table raw_orders as select 12.25::double as amount")

    class Client:
        cfg = Config()

        def ask(self, task, prompt, kind, *rest):
            assert "raw_supply" not in json.dumps(prompt)
            return json.dumps(
                dict(
                    answers=[
                        dict(
                            model="stg_orders", plan="project", sql="select amount from main.raw_orders"
                        )
                    ]
                )
            )

    monkeypatch.setattr(cli, "configuration", lambda: (Config(), "offline"))
    monkeypatch.setattr(cli, "Gemini", lambda *args: Client())
    monkeypatch.setattr(cli, "Ledger", lambda *args: None)
    out = tmp_path / "run"
    cli.main(
        [
            "--profile",
            "--review-types",
            "--money-types",
            "--currency-example",
            "sibling",
            "--model",
            "stg_orders",
            "--project",
            str(project),
            "--input",
            "raw_orders",
            "--database",
            str(db),
            "--objective",
            "Stage amounts",
            "--generate",
            "--output",
            str(out),
        ]
    )
    assert load(out / "checks.json")["currency"]["accepted"]
    assert "DECIMAL(12,2)" in load(out / "selected.json")["models/stg_orders.sql"]

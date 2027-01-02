import duckdb
import pytest
from sql_engineering_agent.semantics.shape import transform, expand, staging_type, preserved
from sql_engineering_agent.planning.__main__ import main


@pytest.fixture
def stage(tmp_path):
    db = tmp_path / "src.duckdb"
    with duckdb.connect(str(db)) as con:
        con.execute("""create table incoming as select * from
            (values (1::bigint, 7::bigint, '2026-02-01 18:15:00+04'::timestamptz, 'open', 4, 5),
                    (1, 7, '2026-02-01 18:15:00+04', 'open', 4, 5),
                    (2,null,null,'closed', 2, 6))
            rows(order_id,quantity,created_at,status,secret_token,email)""")
        cols = {k: str(v) for k, v, *_ in con.execute("select * from incoming").description}
    return db, dict(
        model="stg_orders",
        published={},
        inputs=dict(incoming=dict(columns=cols)),
        projection="documented_minimum",
        keys=[],
        interface=dict(fields=["order_id"], projection="partial"),
    )


def test_apply_both_with_roundtrip_and_utc(stage):
    db, c = stage
    sql, info = transform(db, "select order_id, quantity from incoming", c)
    assert info["added"] == ["created_at", "status"]
    assert set(info["casts"]) == {"quantity", "created_at"}
    with duckdb.connect(str(db)) as con:
        rows = con.execute(sql).fetchall()
        assert len(rows) == 3 and rows[0] == rows[1] and rows[2][1] is None
        assert rows[0][2].hour == 14
    assert not transform(db, sql, c)[1]["accepted"]


@pytest.mark.parametrize(
    "query",
    [
        "select distinct order_id from incoming",
        "select * from incoming",
        "select sum(quantity) from incoming",
        "select order_id from incoming group by order_id",
        "select order_id from incoming limit 1",
        "select order_id from other",
    ],
)
def test_never_invent_fields_in_complex_selects(stage, query):
    assert expand(query, stage[1]) == (query, [])


@pytest.mark.parametrize(
    "field,source,expected",
    [
        ("measurement_id", "BIGINT", None),
        ("amount_cents", "BIGINT", None),
        ("area_code", "BIGINT", "VARCHAR"),
        ("lower_bound", "BIGINT", "DOUBLE"),
        ("previous_hours", "DOUBLE", "INTEGER"),
        ("value", "DOUBLE", None),
        ("event_count", "BIGINT", "INTEGER"),
    ],
)
def test_staging_rules(field, source, expected):
    assert staging_type(field, source) == expected


def test_honor_exact_projection_and_declared_width(stage):
    db, c = stage
    c.update(projection="exact", published={"quantity": {"type": "BIGINT"}})
    sql = "select order_id,quantity from incoming"
    assert transform(db, sql, c)[0] == sql


def test_no_narrowing_of_large_or_fractional_values(stage):
    db, c = stage
    sql = "select 3000000000::bigint as quantity, 3.4::double as wait_hours"
    assert transform(db, sql, c, False)[0] == sql
    assert not transform(db, "select * from absent", c)[1]["accepted"]


def test_preservation_detects_row_loss():
    with duckdb.connect() as con:
        con.execute("create table __original as select 1 as id union all select 1")
        con.execute("create table __proposal as select 1 as id")
        assert not preserved(con, {})


def test_cli_rejects_implicit_expansion():
    with pytest.raises(SystemExit):
        main(["--project", ".", "--model", "orders", "--expand-fields"])

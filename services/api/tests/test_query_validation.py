import pytest

from app.services.query_validation import validate_interactive_sql, validate_workflow_sql


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 AS id",
        "SELECT ';' AS value; -- trailing comment",
        'SELECT "column;name" FROM orders',
        "WITH ids AS (SELECT 1 AS id) SELECT id FROM ids",
        "WITH a AS (SELECT 1), b AS (SELECT 2) SELECT * FROM a, b;",
    ],
)
def test_accepts_single_read_only_select(sql: str) -> None:
    validate_interactive_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO orders VALUES (1)",
        "CREATE TABLE copied AS SELECT * FROM orders",
        "WITH ids AS (SELECT 1) INSERT INTO orders SELECT * FROM ids",
        "WITH changed AS (DELETE FROM orders RETURNING id) SELECT * FROM changed",
        "SELECT 1; SELECT 2",
        "SELECT 1; DROP TABLE orders",
        "EXPLAIN SELECT 1",
        "WITH ids AS (SELECT 1) VALUES (1)",
        "/* comment only */",
        "SELECT (1",
    ],
)
def test_rejects_writes_multiple_statements_and_invalid_shapes(sql: str) -> None:
    with pytest.raises(ValueError):
        validate_interactive_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "CREATE TABLE iceberg.curated.new_table AS SELECT 1 AS id",
        "CREATE TABLE IF NOT EXISTS iceberg.curated.new_table AS "
        "WITH ids AS (SELECT 1 AS id) SELECT * FROM ids;",
    ],
)
def test_workflow_accepts_select_and_ctas(sql: str) -> None:
    validate_workflow_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE VIEW copied AS SELECT 1",
        "INSERT INTO orders VALUES (1)",
        "CREATE TABLE copied AS DELETE FROM orders",
        "CREATE TABLE copied AS SELECT 1; DROP TABLE copied",
    ],
)
def test_workflow_rejects_non_ctas_writes(sql: str) -> None:
    with pytest.raises(ValueError, match="Workflow SQL"):
        validate_workflow_sql(sql)

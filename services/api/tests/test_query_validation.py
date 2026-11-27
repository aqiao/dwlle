import pytest

from app.services.query_validation import validate_interactive_sql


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

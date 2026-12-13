import pytest

from app.services.sql_validator import validate_sql

TABLES = {"invoices", "customers", "shipments", "products", "invoice_lines"}


def check(sql: str):
    return validate_sql(sql, allowed_tables=TABLES, schema="supply_chain", max_rows=1000)


def test_simple_select_gets_limit():
    out = check("SELECT customer_id, SUM(subtotal) AS revenue FROM invoices GROUP BY customer_id")
    assert out.ok, out.error
    assert "LIMIT 1001" in out.sql
    assert out.tables == ["invoices"]


def test_existing_limit_kept_and_fences_stripped():
    out = check("```sql\nSELECT * FROM supply_chain.invoices LIMIT 5;\n```")
    assert out.ok, out.error
    assert "LIMIT 5" in out.sql and "1001" not in out.sql


def test_cte_and_join_allowed():
    sql = """
    WITH rev AS (SELECT customer_id, SUM(subtotal) s FROM invoices GROUP BY 1)
    SELECT c.customer_name, rev.s FROM rev JOIN customers c ON c.customer_id = rev.customer_id
    ORDER BY rev.s DESC LIMIT 10
    """
    out = check(sql)
    assert out.ok, out.error
    assert out.tables == ["customers", "invoices"]


def test_union_wrapped_with_limit():
    out = check("SELECT carrier FROM shipments UNION SELECT 'x'")
    assert out.ok, out.error
    assert "LIMIT 1001" in out.sql


@pytest.mark.parametrize("sql", [
    "DELETE FROM invoices",
    "DROP TABLE invoices",
    "UPDATE invoices SET status = 'Paid'",
    "INSERT INTO invoices VALUES (1)",
    "SELECT 1; DROP TABLE invoices",
    "SELECT * INTO new_table FROM invoices",
    "TRUNCATE invoices",
])
def test_writes_rejected(sql):
    assert not check(sql).ok


def test_unknown_table_rejected():
    out = check("SELECT * FROM pg_user")
    assert not out.ok and "Unknown table" in out.error


def test_other_schema_rejected():
    out = check("SELECT * FROM app.users")
    assert not out.ok and "Schema" in out.error


def test_dangerous_function_rejected():
    out = check("SELECT pg_sleep(10)")
    assert not out.ok and "pg_sleep" in out.error


def test_syntax_error():
    out = check("SELEC customer FROM")
    assert not out.ok


def test_rejects_empty_select():
    for sql in ("SELECT", "SELECT LIMIT 10", "SELECT 1"):
        out = validate_sql(sql, allowed_tables={"invoices"}, schema="supply_chain", max_rows=100)
        assert not out.ok, sql

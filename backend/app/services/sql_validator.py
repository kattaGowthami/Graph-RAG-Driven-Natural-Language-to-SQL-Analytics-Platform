"""Static safety checks for LLM-generated SQL, before it reaches the database."""

from __future__ import annotations

import re

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from app.schemas.agents import ValidationOutcome

_FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert, exp.Update, exp.Delete, exp.Drop, exp.Create, exp.Alter,
    exp.Command, exp.Merge, exp.TruncateTable, exp.Grant, exp.Into, exp.Copy,
)
_FORBIDDEN_FUNCS = re.compile(r"^(pg_|lo_|dblink|current_setting|set_config|query_to_xml|version$)", re.IGNORECASE)
_FENCE = re.compile(r"^```(?:sql)?\s*|\s*```$", re.IGNORECASE)


def clean_sql(sql: str) -> str:
    return _FENCE.sub("", sql.strip()).strip().rstrip(";").strip()


def validate_sql(
    sql: str, *, allowed_tables: set[str], schema: str | None, max_rows: int, dialect: str = "postgres"
) -> ValidationOutcome:
    """Parse with sqlglot in the target dialect and enforce: one read-only query over known tables only."""
    sql = clean_sql(sql)
    if not sql:
        return ValidationOutcome(ok=False, error="Empty SQL.")
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect or None) if s is not None]
    except ParseError as e:
        return ValidationOutcome(ok=False, error=f"SQL syntax error: {str(e).splitlines()[0]}")
    if len(statements) != 1:
        return ValidationOutcome(ok=False, error="Exactly one SQL statement is allowed.")

    stmt = statements[0]
    if not isinstance(stmt, exp.Query):
        return ValidationOutcome(ok=False, error="Only read-only SELECT queries are allowed.")
    if isinstance(stmt, exp.Select) and not stmt.expressions:
        return ValidationOutcome(ok=False, error="The SELECT has no columns. Write a complete query.")
    if (bad := stmt.find(*_FORBIDDEN_NODES)) is not None:
        return ValidationOutcome(ok=False, error=f"Forbidden operation in query: {bad.key.upper()}.")

    for fn in stmt.find_all(exp.Func):
        name = fn.name if isinstance(fn, exp.Anonymous) else fn.sql_name()
        if name and _FORBIDDEN_FUNCS.match(name):
            return ValidationOutcome(ok=False, error=f"Function {name}() is not allowed.")

    cte_names = {cte.alias_or_name.lower() for cte in stmt.find_all(exp.CTE)}
    used: set[str] = set()
    for table in stmt.find_all(exp.Table):
        name = table.name.lower()
        if not name:  # e.g. table functions like generate_series
            continue
        if table.db and (schema is None or table.db.lower() != schema.lower()):
            allowed = f"use '{schema}' only" if schema else "do not qualify table names"
            return ValidationOutcome(ok=False, error=f"Schema '{table.db}' is not allowed; {allowed}.")
        if name in cte_names and not table.db:
            continue
        if name not in allowed_tables:
            return ValidationOutcome(
                ok=False,
                error=f"Unknown table '{table.name}'. Available tables: {', '.join(sorted(allowed_tables))}.",
            )
        used.add(name)

    if not used:
        return ValidationOutcome(ok=False, error="The query must read from at least one table in the schema.")

    # Cap the result size (one extra row lets the executor detect truncation).
    if not stmt.args.get("limit"):
        if isinstance(stmt, exp.Select):
            stmt = stmt.limit(max_rows + 1)
        else:
            stmt = exp.select("*").from_(stmt.subquery("q")).limit(max_rows + 1)

    return ValidationOutcome(ok=True, sql=stmt.sql(dialect=dialect or None, pretty=True), tables=sorted(used))

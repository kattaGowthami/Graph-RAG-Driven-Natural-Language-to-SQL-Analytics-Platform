"""Static safety checks for LLM-generated (or human-edited) SQL, before it reaches the database.

- `validate_sql`: questions. One read-only SELECT over known tables, with a row cap.
- `validate_change`: data changes. One simple INSERT / UPDATE / DELETE on one known table. It is never run directly:
  it goes to a preview and then waits for a human approval (app/services/change_requests.py).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from app.schemas.agents import ValidationOutcome

_DML = (exp.Insert, exp.Update, exp.Delete)
_FORBIDDEN_ALWAYS: tuple[type[exp.Expression], ...] = (
    exp.Drop, exp.Create, exp.Alter, exp.Command, exp.Merge, exp.TruncateTable, exp.Grant, exp.Into, exp.Copy,
    exp.Lock,
)
# Functions that read server settings, files, other databases or whole tables by name.
_FORBIDDEN_FUNCS = re.compile(
    r"^(pg_|lo_|dblink|current_setting|set_config|\w*_to_xml|\w*_to_xmlschema|\w*_to_xml_and_xmlschema"
    r"|xmltable|version$|current_version$|current_user$|session_user$|current_role$|current_database$"
    r"|current_catalog$|current_schemas?$|has_\w+_privilege$|inet_|txid_|nextval$|setval$|load_file$|sleep$"
    r"|benchmark$|load_extension$)",
    re.IGNORECASE,
)
_FENCE = re.compile(r"^```(?:sql)?\s*|\s*```$", re.IGNORECASE)


def clean_sql(sql: str) -> str:
    return _FENCE.sub("", sql.strip()).strip().rstrip(";").strip()


def _parse_one(sql: str, dialect: str) -> tuple[exp.Expression | None, str | None]:
    sql = clean_sql(sql)
    if not sql:
        return None, "Empty SQL."
    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect or None) if s is not None]
    except SqlglotError as e:
        return None, f"SQL syntax error: {str(e).splitlines()[0]}"
    if len(statements) != 1:
        return None, "Exactly one SQL statement is allowed."
    return statements[0], None


def _forbidden_function(stmt: exp.Expression) -> str | None:
    for fn in stmt.find_all(exp.Func):
        name = fn.name if isinstance(fn, exp.Anonymous) else fn.sql_name()
        if name and _FORBIDDEN_FUNCS.match(name):
            return f"Function {name.lower()}() is not allowed."
    return None


def _is_cte_reference(table: exp.Table) -> bool:
    """True if this name refers to a CTE that is really visible here. A CTE defined somewhere else in the query
    (or the CTE's own body) must not hide a real table of the same name."""
    name = table.name.lower()
    child: exp.Expression = table
    node = table.parent
    while node is not None:
        if isinstance(node, exp.With):
            for cte in node.expressions:
                if cte is child and not node.args.get("recursive"):
                    break  # a non-recursive CTE sees only the ones defined before it
                if cte.alias_or_name.lower() == name:
                    return True
        else:
            with_ = node.args.get("with_") or node.args.get("with")
            if with_ is not None and with_ is not child and any(
                    c.alias_or_name.lower() == name for c in with_.expressions):
                return True
        child, node = node, node.parent
    return False


def _check_tables(stmt: exp.Expression, allowed_tables: set[str], schema: str | None) -> tuple[set[str], str | None]:
    used: set[str] = set()
    for table in stmt.find_all(exp.Table):
        name = table.name.lower()
        if not name:  # e.g. table functions like generate_series
            continue
        if table.catalog:
            return used, f"Do not write a database name ('{table.catalog}') in front of a table."
        if table.db and (schema is None or table.db.lower() != schema.lower()):
            allowed = f"use '{schema}' only" if schema else "do not qualify table names"
            return used, f"Schema '{table.db}' is not allowed; {allowed}."
        if not table.db and _is_cte_reference(table):
            continue
        if name not in allowed_tables:
            return used, f"Unknown table '{table.name}'. Available tables: {', '.join(sorted(allowed_tables))}."
        used.add(name)
    return used, None


def pin_dates(stmt: exp.Expression, as_of: dt.date) -> exp.Expression:
    """Replace "now" (CURRENT_DATE, NOW(), GETDATE(), ...) with a fixed date, so that "last month" means the last
    month *in the data* and not a month the data does not cover yet."""

    def swap(node: exp.Expression) -> exp.Expression:
        if isinstance(node, exp.CurrentDate):
            return exp.cast(exp.Literal.string(as_of.isoformat()), "DATE")
        is_now = isinstance(node, exp.CurrentTimestamp | exp.CurrentDatetime | exp.Localtimestamp) or (
            isinstance(node, exp.Anonymous) and node.name.lower() == "now")
        return exp.cast(exp.Literal.string(as_of.isoformat()), "TIMESTAMP") if is_now else node

    return stmt.transform(swap)


def _cap_rows(stmt: exp.Query, max_rows: int) -> exp.Query:
    """At most max_rows + 1 rows (one extra lets the executor detect truncation), whatever LIMIT was written."""
    limit = stmt.args.get("limit")
    if limit is not None:
        value = limit.args.get("count") if isinstance(limit, exp.Fetch) else limit.expression
        percent = limit.args.get("limit_options") is not None
        if isinstance(value, exp.Literal) and value.is_int and int(value.name) <= max_rows and not percent:
            return stmt
    if isinstance(stmt, exp.Select):
        return stmt.limit(max_rows + 1)
    if limit is not None:
        stmt.set("limit", None)
    return exp.select("*").from_(stmt.subquery("q")).limit(max_rows + 1)


def validate_sql(
    sql: str, *, allowed_tables: set[str], schema: str | None, max_rows: int, dialect: str = "postgres",
    as_of: dt.date | None = None,
) -> ValidationOutcome:
    """Parse with sqlglot in the target dialect and enforce: one read-only query over known tables only."""
    stmt, error = _parse_one(sql, dialect)
    if stmt is None:
        return ValidationOutcome(ok=False, error=error)
    if not isinstance(stmt, exp.Query):
        return ValidationOutcome(ok=False, error="Only read-only SELECT queries are allowed.")
    if isinstance(stmt, exp.Select) and not stmt.expressions:
        return ValidationOutcome(ok=False, error="The SELECT has no columns. Write a complete query.")
    if (bad := stmt.find(*_FORBIDDEN_ALWAYS, *_DML)) is not None:
        return ValidationOutcome(ok=False, error=f"Forbidden operation in query: {bad.key.upper()}.")
    if error := _forbidden_function(stmt):
        return ValidationOutcome(ok=False, error=error)
    used, error = _check_tables(stmt, allowed_tables, schema)
    if error:
        return ValidationOutcome(ok=False, error=error)
    if not used:
        return ValidationOutcome(ok=False, error="The query must read from at least one table in the schema.")

    if as_of is not None:
        stmt = pin_dates(stmt, as_of)
    stmt = _cap_rows(stmt, max_rows)
    return ValidationOutcome(ok=True, sql=stmt.sql(dialect=dialect or None, pretty=True), tables=sorted(used))


# --------------------------------------------------------------------------- data changes


@dataclass
class ChangePlan:
    """A checked INSERT / UPDATE / DELETE, plus the parts needed to preview the rows it touches."""

    operation: str  # insert | update | delete
    table: str
    sql: str  # normalized statement
    target_sql: str  # table (with alias) for "SELECT ... FROM <target> WHERE <where>"
    where_sql: str | None


def validate_change(sql: str, *, allowed_tables: set[str], schema: str | None,
                    primary_keys: dict[str, str] | None = None,
                    dialect: str = "postgres") -> tuple[ChangePlan | None, str | None]:
    """(plan, None) if the statement is a simple change to one known table, else (None, reason)."""
    stmt, error = _parse_one(sql, dialect)
    if stmt is None:
        return None, error
    if not isinstance(stmt, _DML):
        return None, "Only one INSERT, UPDATE or DELETE statement is allowed."
    if stmt.args.get("with_") or stmt.args.get("with") or stmt.find(exp.With):
        return None, "WITH is not allowed in a data change. Use a simple statement with a WHERE clause."
    if any(node is not stmt for node in stmt.find_all(*_DML)):
        return None, "Only one data change per statement is allowed."
    if (bad := stmt.find(*_FORBIDDEN_ALWAYS)) is not None:
        return None, f"Forbidden operation in data change: {bad.key.upper()}."
    if stmt.args.get("returning"):
        return None, "Remove RETURNING: the preview already shows the affected rows."
    if error := _forbidden_function(stmt):
        return None, error
    _, error = _check_tables(stmt, allowed_tables, schema)
    if error:
        return None, error

    target = stmt.this.this if isinstance(stmt.this, exp.Schema) else stmt.this
    if not isinstance(target, exp.Table) or target.args.get("joins"):
        return None, "The change must target exactly one table."
    table = target.name.lower()

    where = stmt.args.get("where")
    if isinstance(stmt, exp.Insert):
        if stmt.args.get("conflict") or stmt.args.get("overwrite"):
            return None, "ON CONFLICT is not allowed: it could change existing rows without showing them."
        if not isinstance(stmt.this, exp.Schema):
            return None, "List the column names in the INSERT."
        if stmt.args.get("expression") is None:
            return None, "The INSERT has no values."
    else:
        if where is None:
            return None, f"{stmt.key.upper()} needs a WHERE clause that names the rows to change."
        if any(stmt.args.get(k) for k in ("from_", "from", "using", "limit", "order", "cluster")):
            return None, "Do not join other tables in the change. Use a sub-query in WHERE instead."
    if isinstance(stmt, exp.Update):
        pk = (primary_keys or {}).get(table)
        for assignment in stmt.expressions:
            left = assignment.this if isinstance(assignment, exp.EQ) else None
            if not isinstance(left, exp.Column):
                return None, "Write the change as SET column = value."
            if pk and left.name.lower() == pk.lower():
                return None, f"The primary key {pk} cannot be changed."

    return ChangePlan(
        operation=stmt.key, table=table, sql=stmt.sql(dialect=dialect or None, pretty=True),
        target_sql=target.sql(dialect=dialect or None),
        where_sql=where.this.sql(dialect=dialect or None) if where is not None else None,
    ), None


_NUMBER_WORDS = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
                 "nine": 9, "ten": 10, "double": 2, "twice": 2, "triple": 3, "half": 0.5, "halve": 0.5}
_UNITS = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "lakh": 1e5, "crore": 1e7}
_SAID_NUMBER = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|m|million|lakh|crore)?\b", re.IGNORECASE)


def _numbers_said(text: str) -> set[float]:
    said = {float(v) for w, v in _NUMBER_WORDS.items() if re.search(rf"\b{w}\b", text, re.IGNORECASE)}
    for digits, unit in _SAID_NUMBER.findall(text):
        value = float(digits.replace(",", ""))
        said |= {value, value * _UNITS.get(unit.lower(), 1)}
    if re.search(r"%|percent", text, re.IGNORECASE):  # "raise by 10%" may be written * 1.1, * 0.1 or * 10 / 100
        said |= {x for v in list(said) for x in (v / 100, 1 + v / 100, 1 - v / 100)} | {100.0}
    return said


def _value_was_said(literal: exp.Literal, text: str, numbers: set[float]) -> bool:
    if not literal.is_string:
        value = float(literal.name)
        if value == 1 and isinstance(literal.parent, exp.Add) and literal.parent.find(exp.Max):
            return True  # MAX(id) + 1: the next free key
        return any(abs(value - n) < 1e-9 for n in numbers)
    value = literal.name.strip().strip("%").lower()
    if not value or value in text:
        return True
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}.*", value):  # "Dec 5" or "5/12/2026" written as an ISO date
        return float(value[8:10]) in numbers
    if re.fullmatch(r"-?[\d.]+", value):
        return float(value) in numbers
    # "cancel invoice 7" -> 'Cancelled': same word, other ending
    return all(any(w[:5] == t[:5] for t in re.findall(r"\w+", text)) for w in re.findall(r"\w+", value))


def values_not_from_user(sql: str, said: str, dialect: str = "postgres") -> list[str]:
    """Where a change uses a value the user never gave: column names, or "" for the record selection (WHERE).
    A model that is missing a value tends to invent one, and an invented number looks just like a real one."""
    stmt = sqlglot.parse_one(sql, read=dialect or None)
    text, numbers = said.lower(), _numbers_said(said)

    def invented(node: exp.Expression | None) -> bool:
        return node is not None and any(not _value_was_said(x, text, numbers) for x in node.find_all(exp.Literal))

    if isinstance(stmt, exp.Update):
        parts = [(a.this.name, a.expression) for a in stmt.expressions]
    elif isinstance(stmt, exp.Insert) and isinstance(stmt.expression, exp.Values):
        columns = [c.name for c in stmt.this.expressions]
        parts = [pair for row in stmt.expression.expressions for pair in zip(columns, row.expressions, strict=False)]
    else:
        parts = [("", stmt.args.get("expression"))]
    parts.append(("", stmt.args.get("where")))
    return list(dict.fromkeys(name for name, node in parts if invented(node)))

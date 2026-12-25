"""Explain what an answer assumed, read straight from the SQL that produced it (no LLM).

Most wrong answers are not crashes but silent assumptions: revenue with or without tax, which date range, which
statuses were excluded. Listing them under every answer lets a business user spot a wrong assumption immediately.
"""

from __future__ import annotations

import re

import sqlglot
from sqlglot import exp

from app.services.metadata import Catalog

_OPS = {exp.EQ: ("is", "is"), exp.NEQ: ("is not", "is not"), exp.GT: ("is above", "is after"),
        exp.GTE: ("is at least", "is on or after"), exp.LT: ("is below", "is before"),
        exp.LTE: ("is at most", "is on or before"), exp.Like: ("matches", "matches"),
        exp.ILike: ("matches", "matches")}
_DATE = re.compile(r"^'?\d{4}-\d{2}-\d{2}|^CAST\('\d{4}-|CURRENT_DATE|DATE_TRUNC|INTERVAL|NOW\(", re.IGNORECASE)
_AGG = {exp.Sum: "sum of", exp.Avg: "average of", exp.Count: "count of", exp.Max: "maximum of", exp.Min: "minimum of"}


def _col(e: exp.Expression) -> str:
    return e.name.replace("_", " ") if isinstance(e, exp.Column) else e.sql(dialect="postgres")


def _condition(e: exp.Expression) -> str:
    if isinstance(e, exp.Not) and isinstance(e.this, exp.In):
        return f"{_col(e.this.this)} is not one of {', '.join(x.sql() for x in e.this.expressions)}"
    if isinstance(e, exp.In):
        if e.args.get("query"):
            return f"{_col(e.this)} is in a sub-query"
        return f"{_col(e.this)} is one of {', '.join(x.sql() for x in e.expressions)}"
    if isinstance(e, exp.Between):
        return f"{_col(e.this)} is between {e.args['low'].sql()} and {e.args['high'].sql()}"
    if isinstance(e, exp.Is):  # newer sqlglot marks IS NOT with negate=True
        return f"{_col(e.this)} is {'not ' if e.args.get('negate') else ''}{e.expression.sql().lower()}"
    if isinstance(e, exp.Not) and isinstance(e.this, exp.Is):
        return f"{_col(e.this.this)} is not {e.this.expression.sql().lower()}"
    for kind, (word, date_word) in _OPS.items():
        if isinstance(e, kind):
            rhs = e.expression.sql(dialect="postgres")
            return f"{_col(e.this)} {date_word if _DATE.search(rhs) else word} {rhs}"
    return e.sql(dialect="postgres")


def _conjuncts(e: exp.Expression) -> list[exp.Expression]:
    return [*_conjuncts(e.this), *_conjuncts(e.expression)] if isinstance(e, exp.And) else [e]


def sql_assumptions(sql: str, catalog: Catalog | None = None, question: str = "") -> list[str]:
    try:
        stmt = sqlglot.parse_one(sql, read="postgres")
    except Exception:  # noqa: BLE001 - unparsable SQL: nothing to explain
        return []
    select = stmt if isinstance(stmt, exp.Select) else stmt.find(exp.Select)
    if select is None:
        return []
    out: list[str] = []

    tables = sorted({t.name for t in stmt.find_all(exp.Table)})
    if tables:
        out.append(f"Data from: {', '.join(tables)}.")

    for proj in select.expressions:
        alias = proj.alias_or_name
        agg = next((a for a in proj.find_all(*_AGG) if a), None)
        if agg is not None and alias:
            target = _col(agg.this) if agg.this else "*"
            if isinstance(agg, exp.Count) and target in ("*", ""):
                target = "rows"
            out.append(f"'{alias}' = {_AGG[type(agg)]} {target}.")

    where = select.args.get("where")
    if where is not None:
        conds = [_condition(c) for c in _conjuncts(where.this)]
        out.append("Only rows where " + "; ".join(conds) + ".")
    if select.args.get("having") is not None:
        out.append(f"Groups kept only if {select.args['having'].this.sql(dialect='postgres')}.")
    limit = select.args.get("limit")
    if limit is not None:
        try:
            n = int(limit.expression.sql())
            if n <= 100:
                out.append(f"Shows the first {n} rows{' after sorting' if select.args.get('order') else ''}.")
        except (ValueError, AttributeError):
            pass

    if catalog is not None and question:
        from app.rag.retriever import mentioned_terms  # local import: rag depends on services

        names = {f"term:{g.term}": g for g in catalog.glossary}
        for key in mentioned_terms(question, catalog):
            g = names[key]
            out.append(f"'{g.term}' means: {g.definition}")
    return out

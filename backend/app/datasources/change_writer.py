"""The only code that can change business data. It has its own connection (DOMAIN_WRITE_URL) with a database role that
may INSERT/UPDATE/DELETE rows but not create, alter or drop tables. Questions never use it.

preview()  runs the change in a transaction, records the rows before and after, then always rolls back.
apply()    runs it again and commits, but only if the rows before and after are exactly the ones the reviewer saw.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from sqlalchemy import Connection, Engine, create_engine, text

from app.config import get_settings
from app.datasources.sqlalchemy_source import escape_binds, to_json_value
from app.services.sql_validator import ChangePlan

Rows = list[dict[str, Any]]


class ChangeError(Exception):
    """The change cannot be made as written (too many rows, nothing matches, ...)."""


class ChangeDrift(ChangeError):
    """The data is no longer what the reviewer saw."""


@dataclass
class ChangePreview:
    before: Rows
    after: Rows

    @property
    def affected(self) -> int:
        return max(len(self.before), len(self.after))


def _rows(result) -> Rows:
    keys = list(result.keys())
    rows = [{k: to_json_value(v) for k, v in zip(keys, r, strict=True)} for r in result]
    return json.loads(json.dumps(rows, default=str))  # same shape as rows read back from the app database


class ChangeWriter:
    def __init__(self, url: str, *, schema: str | None, max_rows: int, timeout_ms: int) -> None:
        self.schema, self.max_rows, self.timeout_ms = schema, max_rows, timeout_ms
        self.engine: Engine = create_engine(url, pool_pre_ping=True, pool_size=2, max_overflow=2)
        if self.engine.dialect.name != "postgresql":
            raise ValueError("Data changes with approval are only supported on PostgreSQL.")

    def _run(self, conn: Connection, plan: ChangePlan, primary_key: str | None) -> ChangePreview:
        """Execute inside the caller's open transaction and return the rows before and after."""
        conn.execute(text(f"SET LOCAL statement_timeout = {int(self.timeout_ms)}"))
        conn.execute(text("SET LOCAL lock_timeout = '5s'"))
        if self.schema:
            conn.execute(text(f'SET LOCAL search_path TO "{self.schema}"'))

        order = f' ORDER BY "{primary_key}"' if primary_key else ""
        before: Rows = []
        if plan.where_sql is not None:
            # FOR UPDATE: nobody else can change these rows between this look and the change below.
            before = _rows(conn.execute(text(escape_binds(
                f"SELECT * FROM {plan.target_sql} WHERE {plan.where_sql}{order} "
                f"LIMIT {self.max_rows + 1} FOR UPDATE"))))
            if len(before) > self.max_rows:
                raise ChangeError(f"This would change more than {self.max_rows} rows, which is the limit for one "
                                  "request. Narrow the WHERE clause.")
            if not before:
                raise ChangeError("No rows match, so there is nothing to change. Check the name or ID.")
        result = conn.execute(text(escape_binds(f"{plan.sql}\nRETURNING *")))
        changed = _rows(result)
        if len(changed) > self.max_rows:
            raise ChangeError(f"This would change more than {self.max_rows} rows, which is the limit for one request.")
        if not changed:
            raise ChangeError("The statement changes no rows.")
        if plan.where_sql is not None and len(changed) != len(before):
            raise ChangeError("The statement changes different rows than its WHERE clause selects.")
        if primary_key:
            changed.sort(key=lambda r: (r.get(primary_key) is None, r.get(primary_key)))
        return ChangePreview(before=before, after=[] if plan.operation == "delete" else changed)

    def preview(self, plan: ChangePlan, primary_key: str | None) -> ChangePreview:
        with self.engine.connect() as conn:
            try:
                return self._run(conn, plan, primary_key)
            finally:
                conn.rollback()  # a preview never changes data

    def apply(self, plan: ChangePlan, primary_key: str | None, *, before: Rows, after: Rows) -> None:
        with self.engine.begin() as conn:  # commits at the end; any exception rolls back
            now = self._run(conn, plan, primary_key)
            if now.before != before or now.after != after:
                raise ChangeDrift("The data changed after this preview was made.")

    def close(self) -> None:
        self.engine.dispose()


@lru_cache
def get_change_writer() -> ChangeWriter | None:
    """None when DOMAIN_WRITE_URL is empty: the app is then fully read-only."""
    s = get_settings()
    if not s.domain_write_url:
        return None
    return ChangeWriter(s.domain_write_url, schema=s.domain_schema, max_rows=s.max_change_rows,
                        timeout_ms=s.query_timeout_ms)

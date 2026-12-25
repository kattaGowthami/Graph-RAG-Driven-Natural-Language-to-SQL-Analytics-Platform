"""SQLAlchemy-based data sources. One generic client plus small dialect-specific read-only/timeout hooks."""

from __future__ import annotations

import datetime as dt
import uuid
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import Connection, Engine, create_engine, text

from app.datasources.base import DataSourceClient
from app.schemas.agents import ColumnInfo, QueryResult


def to_json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dt.datetime) and value.time() == dt.time(0):
        return value.date().isoformat()  # DATE_TRUNC results: show 2026-01-01, not 2026-01-01T00:00:00+00:00
    if isinstance(value, dt.datetime | dt.date | dt.time):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return value.total_seconds()
    if isinstance(value, uuid.UUID | memoryview | bytes):
        return str(value)
    return value


def escape_binds(sql: str) -> str:
    """Generated SQL has no bind parameters, so a colon is just a colon: without this, a literal such as 'a :b' is
    read by SQLAlchemy as a missing parameter named b."""
    return sql.replace(":", "\\:")


def infer_kind(values: list[Any]) -> str:
    sample = next((v for v in values if v is not None), None)
    if isinstance(sample, bool):
        return "boolean"
    if isinstance(sample, int | float | Decimal):
        return "number"
    if isinstance(sample, dt.date | dt.datetime):
        return "date"
    if isinstance(sample, str) and len(sample) >= 10 and sample[4:5] == "-" and sample[7:8] == "-":
        try:  # SQLite returns dates as ISO strings
            dt.date.fromisoformat(sample[:10])
            return "date"
        except ValueError:
            pass
    return "string"


class SQLAlchemyDataSource(DataSourceClient):
    """Works for any database SQLAlchemy supports. Subclasses add stronger read-only guarantees."""

    dialect: ClassVar[str] = ""
    display_name: ClassVar[str] = "SQL"

    def __init__(self, url: str, *, schema: str | None, max_rows: int, timeout_ms: int,
                 dialect: str | None = None, engine_kwargs: dict[str, Any] | None = None) -> None:
        super().__init__(schema=schema, max_rows=max_rows, timeout_ms=timeout_ms)
        if dialect:
            self.dialect = dialect  # type: ignore[misc]
        self.engine: Engine = create_engine(url, pool_pre_ping=True, **(engine_kwargs or {}))

    # ---- hooks -----------------------------------------------------------------------------------------
    def prepare(self, conn: Connection) -> None:
        """Run at the start of every query transaction: read-only mode, timeout, search path."""

    # ---- API -------------------------------------------------------------------------------------------
    def run_readonly_query(self, sql: str) -> QueryResult:
        with self.engine.connect() as conn:
            self.prepare(conn)
            result = conn.execute(text(escape_binds(sql)))
            keys = list(result.keys())
            raw_rows = result.fetchmany(self.max_rows + 1)
            conn.rollback()  # never commit anything

        truncated = len(raw_rows) > self.max_rows
        raw_rows = raw_rows[: self.max_rows]
        columns = [ColumnInfo(name=k, kind=infer_kind([r[i] for r in raw_rows])) for i, k in enumerate(keys)]
        rows = [{k: to_json_value(r[i]) for i, k in enumerate(keys)} for r in raw_rows]
        return QueryResult(columns=columns, rows=rows, row_count=len(rows), truncated=truncated)

    def ping(self) -> bool:
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True

    def close(self) -> None:
        self.engine.dispose()


class PostgresDataSource(SQLAlchemyDataSource):
    dialect: ClassVar[str] = "postgres"
    display_name: ClassVar[str] = "PostgreSQL"

    def prepare(self, conn: Connection) -> None:
        conn.execute(text("SET TRANSACTION READ ONLY"))
        conn.execute(text(f"SET LOCAL statement_timeout = {int(self.timeout_ms)}"))
        if self.schema:
            conn.execute(text(f'SET LOCAL search_path TO "{self.schema}"'))


class MySQLDataSource(SQLAlchemyDataSource):
    dialect: ClassVar[str] = "mysql"
    display_name: ClassVar[str] = "MySQL"

    def prepare(self, conn: Connection) -> None:
        # Session-level settings: this engine is only ever used for read-only analytics queries.
        conn.execute(text("SET SESSION TRANSACTION READ ONLY"))
        conn.execute(text(f"SET SESSION max_execution_time = {int(self.timeout_ms)}"))
        if self.schema:
            conn.execute(text(f"USE `{self.schema}`"))


class SQLiteDataSource(SQLAlchemyDataSource):
    dialect: ClassVar[str] = "sqlite"
    display_name: ClassVar[str] = "SQLite"

    def __init__(self, url: str, **kwargs: Any) -> None:
        kwargs["schema"] = None  # SQLite has no schemas
        super().__init__(url, **kwargs)

    def prepare(self, conn: Connection) -> None:
        conn.exec_driver_sql("PRAGMA query_only = ON")


class SQLServerDataSource(SQLAlchemyDataSource):
    dialect: ClassVar[str] = "tsql"
    display_name: ClassVar[str] = "SQL Server (T-SQL)"


class GenericDataSource(SQLAlchemyDataSource):
    """Fallback for other SQLAlchemy backends (Snowflake, BigQuery, DuckDB, Oracle, ...).
    Use a database user with read-only permissions: no extra session guard is applied."""

    display_name: ClassVar[str] = "ANSI SQL"

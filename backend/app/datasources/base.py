"""Database-client abstraction for the *domain* database (where generated SQL runs).

The graph only needs: which SQL dialect to write/validate, the schema name, and `run_readonly_query(sql)`.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from app.schemas.agents import QueryResult


class DataSourceClient(ABC):
    #: sqlglot dialect name used for parsing/validating, e.g. "postgres", "mysql", "sqlite", "tsql"
    dialect: ClassVar[str] = ""
    #: Human-readable name used in prompts, e.g. "PostgreSQL"
    display_name: ClassVar[str] = "SQL"

    def __init__(self, *, schema: str | None, max_rows: int, timeout_ms: int) -> None:
        self.schema = schema
        self.max_rows = max_rows
        self.timeout_ms = timeout_ms

    @abstractmethod
    def run_readonly_query(self, sql: str) -> QueryResult:
        """Execute an already validated SELECT read-only, with a timeout and a row cap."""

    @abstractmethod
    def ping(self) -> bool: ...

    def close(self) -> None:  # noqa: B027 - optional hook, default does nothing
        return None

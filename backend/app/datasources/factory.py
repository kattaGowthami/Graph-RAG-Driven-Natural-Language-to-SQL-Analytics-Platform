"""Factory: database URL -> DataSourceClient."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy.engine import make_url

from app.config import Settings, get_settings
from app.datasources.base import DataSourceClient
from app.datasources.sqlalchemy_source import (
    GenericDataSource,
    MySQLDataSource,
    PostgresDataSource,
    SQLAlchemyDataSource,
    SQLiteDataSource,
    SQLServerDataSource,
)

# SQLAlchemy backend name (the part before '+driver') -> client class
DATASOURCES: dict[str, type[SQLAlchemyDataSource]] = {
    "postgresql": PostgresDataSource,
    "mysql": MySQLDataSource,
    "mariadb": MySQLDataSource,
    "sqlite": SQLiteDataSource,
    "mssql": SQLServerDataSource,
}

# sqlglot dialects for backends handled by GenericDataSource
GENERIC_DIALECTS = {"snowflake": "snowflake", "bigquery": "bigquery", "duckdb": "duckdb", "oracle": "oracle",
                    "redshift": "redshift", "databricks": "databricks", "trino": "trino"}


def register_datasource(backend: str, cls: type[SQLAlchemyDataSource]) -> None:
    DATASOURCES[backend] = cls


def create_datasource(url: str, *, schema: str | None, max_rows: int, timeout_ms: int,
                      dialect: str | None = None) -> DataSourceClient:
    backend = make_url(url).get_backend_name()
    cls = DATASOURCES.get(backend, GenericDataSource)
    if cls is GenericDataSource and not dialect:
        dialect = GENERIC_DIALECTS.get(backend, "")
    return cls(url, schema=schema, max_rows=max_rows, timeout_ms=timeout_ms, dialect=dialect)


def datasource_from_settings(settings: Settings) -> DataSourceClient:
    return create_datasource(settings.domain_readonly_url, schema=settings.domain_schema,
                             max_rows=settings.max_result_rows, timeout_ms=settings.query_timeout_ms,
                             dialect=settings.domain_dialect)


@lru_cache
def get_datasource() -> DataSourceClient:
    return datasource_from_settings(get_settings())

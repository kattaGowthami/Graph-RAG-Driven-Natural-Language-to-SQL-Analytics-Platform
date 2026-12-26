from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db.models import APP_SCHEMA, Base


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().app_database_url, pool_pre_ping=True, pool_size=10, max_overflow=10)


@lru_cache
def _session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False)


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transactional scope for code outside FastAPI requests (agent nodes, scripts)."""
    session = _session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency."""
    with session_scope() as session:
        yield session


# Changes made after the first release. create_all() only creates missing tables, so existing databases get them here.
_MIGRATIONS = (
    "ALTER TABLE {s}.users ADD COLUMN IF NOT EXISTS password_hash VARCHAR(255)",
    "ALTER TABLE {s}.users ADD COLUMN IF NOT EXISTS role VARCHAR(16) NOT NULL DEFAULT 'viewer'",
    "ALTER TABLE {s}.users ADD COLUMN IF NOT EXISTS token_version INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE {s}.query_runs ADD COLUMN IF NOT EXISTS standalone_question TEXT",
    "ALTER TABLE {s}.query_runs ADD COLUMN IF NOT EXISTS recalled_run_ids JSONB",
)


def init_app_db() -> None:
    """Create missing tables and columns. Safe to run at every start: existing data is never touched."""
    engine = get_engine()
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA IF NOT EXISTS {APP_SCHEMA}"))
    Base.metadata.create_all(engine)
    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            for ddl in _MIGRATIONS:
                conn.execute(text(ddl.format(s=APP_SCHEMA)))

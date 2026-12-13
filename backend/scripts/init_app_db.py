"""Create the `app` schema and tables (users, chat_sessions, messages, query_runs, agent_steps, feedback).

Usage:  uv run python scripts/init_app_db.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import inspect

from app.db.app_db import get_engine, init_app_db
from app.db.models import APP_SCHEMA

if __name__ == "__main__":
    init_app_db()
    tables = inspect(get_engine()).get_table_names(schema=APP_SCHEMA)
    print(f"App database ready. Tables in schema '{APP_SCHEMA}': {', '.join(sorted(tables))}")

"""What "today" means for questions about the data.

The dataset ends on a fixed day, so CURRENT_DATE slowly drifts past it and "this month" returns nothing.
DATA_AS_OF decides which day relative dates are counted from:
  auto        the latest date in DATA_AS_OF_COLUMN (never later than the real today)
  today       the real current date (for a live database)
  YYYY-MM-DD  a fixed day
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import threading
import time

from app.config import Settings
from app.datasources.base import DataSourceClient

log = logging.getLogger(__name__)
_TTL_S = 600.0
_NAME = re.compile(r"^[A-Za-z_]\w*\.[A-Za-z_]\w*$")
_cache: tuple[float, dt.date | None] | None = None
_lock = threading.Lock()


def clear_as_of_cache() -> None:
    global _cache
    with _lock:
        _cache = None


def get_as_of(settings: Settings, datasource: DataSourceClient) -> dt.date | None:
    """The day relative dates are counted from, or None for the real current date."""
    global _cache
    mode = settings.data_as_of.strip().lower()
    if mode == "today":
        return None
    if mode != "auto":
        return dt.date.fromisoformat(mode)
    with _lock:
        if _cache and time.monotonic() - _cache[0] < _TTL_S:
            return _cache[1]
    column = settings.data_as_of_column
    value: dt.date | None = None
    if column and _NAME.match(column):
        table, col = column.split(".")
        try:
            rows = datasource.run_readonly_query(f"SELECT MAX({col}) AS latest FROM {table}").rows
            latest = rows[0]["latest"] if rows else None
            value = min(dt.date.fromisoformat(str(latest)[:10]), dt.date.today()) if latest else None
        except Exception as e:  # noqa: BLE001 - table missing, database down: use the real date
            log.warning("Could not read the latest data date from %s: %s", column, e)
            return None
    with _lock:
        _cache = (time.monotonic(), value)
    return value

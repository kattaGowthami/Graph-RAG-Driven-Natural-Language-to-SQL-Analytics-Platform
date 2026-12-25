"""Verify the numbers in an LLM explanation against the data.

Every number written in an explanation ("$24.9M", "68.8%", "1,234 units") must match a value in the query result,
a computed fact, or the question itself (allowing for normal rounding and K/M/B shorthand). Numbers that match
nothing are reported as unverified: the insight agent gets one retry with the list, and anything still unverified is
flagged in the UI instead of being shown as fact.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_NUMBER = re.compile(r"(?<![\w.])[-+]?\$?\s?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?\s?(%|[kKmMbB](?![a-zA-Z]))?")
_MONTH = (r"(?:January|February|March|April|May|June|July|August|September|October|November|December"
          r"|(?:Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec)\.?)")
_DAY = r"(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
# Dates are not measurements: 2026-11-30, Nov 30, 2025, 30 November 2025 (capitalised, so "margin 30" still counts)
_DATE = re.compile(rf"\b\d{{4}}-\d{{2}}-\d{{2}}\b|\b{_MONTH} {_DAY}\b(?![.,]?\d|%)(?:,? \d{{4}}\b)?"
                   rf"|\b{_DAY} {_MONTH}(?=[\s,.;:)]|$)(?:,? \d{{4}}\b)?")
_SCALE = {"k": 1e3, "m": 1e6, "b": 1e9}


@dataclass
class NumberCheck:
    checked: int
    unverified: list[str]

    @property
    def ok(self) -> bool:
        return not self.unverified


def extract_numbers(text: str) -> list[tuple[str, float, bool]]:
    """(as written, value, is_percent) for each number in the text."""
    out = []
    for m in _NUMBER.finditer(text):
        raw = m.group(0).strip()
        value = float(m.group(1).replace(",", "") + (m.group(2) or ""))
        unit = (m.group(3) or "").lower()
        if unit in _SCALE:
            value *= _SCALE[unit]
        if raw.startswith("-"):
            value = -value
        out.append((raw, value, unit == "%"))
    return out


def _close(x: float, v: float) -> bool:
    if v == 0:
        return abs(x) < 0.006
    tol = max(abs(v) * 0.006, 0.0051)  # rounding to 2 decimals, or 1 decimal of a K/M/B shorthand
    return abs(x - v) <= tol or abs(abs(x) - abs(v)) <= tol  # "dropped by 5%" vs a -5% fact


def check_numbers(text: str, allowed: list[float], context: str = "") -> NumberCheck:
    """`allowed`: values from the data and facts. `context`: question/SQL text whose numbers are also fine."""
    pool = list(allowed)
    pool += [v for _, v, _ in extract_numbers(context)]
    unverified, checked = [], 0
    for raw, value, is_pct in extract_numbers(_DATE.sub(" ", text)):
        if not is_pct and float(value).is_integer() and 0 <= value <= 12:
            continue  # counts like "top 3", "2 carriers", months
        if not is_pct and 1900 <= value <= 2100 and float(value).is_integer():
            continue  # years
        checked += 1
        candidates = [value] + ([value / 100] if is_pct else [])  # 68.8% may be stored as 0.688
        if not any(_close(c, v) for c in candidates for v in pool):
            unverified.append(raw)
    return NumberCheck(checked=checked, unverified=unverified)


def numbers_in_rows(rows: list[dict], limit: int = 1000) -> list[float]:
    vals: list[float] = []
    for r in rows[:limit]:
        for v in r.values():
            if isinstance(v, int | float) and not isinstance(v, bool):
                vals.append(float(v))
    return vals

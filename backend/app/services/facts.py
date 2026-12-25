"""Facts engine: compute the key numbers of a query result in Python, before any LLM sees it.

Small LLMs are bad at arithmetic (summing, percentages, "which month grew most"). So the numbers that make an
explanation interesting are calculated here, exactly, and handed to the insight agent as FACTS. The agent's job
becomes choosing and phrasing facts, not computing them; `number_verification.py` then verifies every number it wrote.

Facts produced (when they make sense for the data):
  - size of the result
  - for each measure: total, average, highest and lowest item, gap between best and the rest
  - for additive measures (sums, counts, amounts): share of the top item and of the top 3 (concentration)
  - for time series: first vs last value and % change, peak period, biggest period-over-period rise and fall
  - outliers (more than 2 standard deviations from the mean)
"""

from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field

from app.schemas.agents import QueryResult

# measure names that are rates/averages: summing them or taking shares of them is meaningless
_NON_ADDITIVE = re.compile(r"(pct|percent|rate|ratio|avg|average|mean|median|margin_pct|share|score|rating|days|"
                           r"time|per_|_per|price|cost_per|utili[sz]ation|dso|aov)", re.IGNORECASE)
_MONEY = re.compile(r"(revenue|sales|amount|cost|price|value|margin|freight|tax|spend|receivable|owed|paid|"
                    r"subtotal|total|profit|discount_amount|credit)", re.IGNORECASE)
_TIME_NAME = re.compile(r"(date|month|year|quarter|week|day|period|time)", re.IGNORECASE)
_ID = re.compile(r"(^id$|_id$)", re.IGNORECASE)


@dataclass
class Facts:
    lines: list[str] = field(default_factory=list)  # human-readable facts for the prompt
    numbers: list[float] = field(default_factory=list)  # every number stated in a fact (for verification)

    def add(self, text: str, *values: float) -> None:
        self.lines.append(text)
        self.numbers.extend(float(v) for v in values)

    def render(self) -> str:
        return "\n".join(f"- {line}" for line in self.lines)


def fmt(value: float, money: bool = False) -> str:
    """12345678.9 -> '12,345,678.90 (≈12.3M)'; small numbers stay as they are."""
    sign = "$" if money else ""
    exact = f"{sign}{value:,.2f}".replace(".00", "") if abs(value) < 1e15 else str(value)
    for div, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= div * 10 or (suffix != "K" and abs(value) >= div):
            return f"{exact} (≈{sign}{value / div:.1f}{suffix})"
    return exact


def pct(part: float, whole: float) -> float:
    return 100.0 * part / whole if whole else 0.0


def _num(v) -> float | None:
    return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None


def compute_facts(result: QueryResult) -> Facts:
    facts = Facts()
    rows = result.rows
    n = len(rows)
    facts.add(f"The result has {result.row_count} row(s){' (truncated)' if result.truncated else ''}.",
              result.row_count)
    if not rows:
        return facts

    cols = [c for c in result.columns]
    measures = [c.name for c in cols if c.kind == "number" and not _ID.search(c.name)]
    labels = [c.name for c in cols if c.name not in measures and not _ID.search(c.name)]
    label = labels[0] if labels else None
    is_time = bool(label) and (next(c.kind for c in cols if c.name == label) == "date" or
                               bool(_TIME_NAME.search(label)))

    def name_of(row: dict) -> str:
        return str(row.get(label)) if label else "the value"

    if n == 1:  # a single row: just state every measure (KPI)
        for m in measures:
            v = _num(rows[0].get(m))
            if v is not None:
                facts.add(f"{m} = {fmt(v, bool(_MONEY.search(m)))}" + (f" for {name_of(rows[0])}" if label else ""), v)
        return facts

    for m in measures[:4]:
        pairs = [(r, _num(r.get(m))) for r in rows]
        pairs = [(r, v) for r, v in pairs if v is not None]
        if len(pairs) < 2:
            continue
        money = bool(_MONEY.search(m)) and not _NON_ADDITIVE.search(m)
        additive = not _NON_ADDITIVE.search(m) and all(v >= 0 for _, v in pairs)
        values = [v for _, v in pairs]
        total, mean = sum(values), statistics.fmean(values)
        hi_r, hi = max(pairs, key=lambda p: p[1])
        lo_r, lo = min(pairs, key=lambda p: p[1])
        facts.add(f"{m}: highest is {name_of(hi_r)} with {fmt(hi, money)}; lowest is {name_of(lo_r)} with "
                  f"{fmt(lo, money)}; average {fmt(mean, money)}.", hi, lo, mean)
        if len(pairs) > 2:
            rest = statistics.fmean([v for r, v in pairs if r is not hi_r])
            rest_lo = statistics.fmean([v for r, v in pairs if r is not lo_r])
            facts.add(f"{m}: {name_of(hi_r)} is {fmt(hi - rest, money)} above the average of the others "
                      f"({fmt(rest, money)}); {name_of(lo_r)} is {fmt(rest_lo - lo, money)} below the average of the "
                      f"others ({fmt(rest_lo, money)}).", hi - rest, rest, rest_lo - lo, rest_lo)
        if additive and not is_time:
            facts.add(f"{m}: total {fmt(total, money)}; {name_of(hi_r)} alone is {pct(hi, total):.1f}% of it.",
                      total, pct(hi, total))
            if len(pairs) >= 5:
                top3 = sum(sorted(values, reverse=True)[:3])
                facts.add(f"{m}: the top 3 make up {pct(top3, total):.1f}% of the total.", pct(top3, total))
        elif additive:
            facts.add(f"{m}: total over all periods {fmt(total, money)}.", total)
        if is_time:
            first_r, first = pairs[0]
            last_r, last = pairs[-1]
            change = pct(last - first, first) if first else 0.0
            facts.add(f"{m}: from {name_of(first_r)} ({fmt(first, money)}) to {name_of(last_r)} ({fmt(last, money)}) "
                      f"is a change of {change:+.1f}%.", first, last, change)
            steps = [(pairs[i][0], pairs[i][1] - pairs[i - 1][1], pairs[i - 1][1]) for i in range(1, len(pairs))]
            up = max(steps, key=lambda s: s[1])
            down = min(steps, key=lambda s: s[1])
            if up[1] > 0:
                facts.add(f"{m}: biggest rise is into {name_of(up[0])}: {fmt(up[1], money)} "
                          f"({pct(up[1], up[2]):+.1f}%).", up[1], pct(up[1], up[2]))
            if down[1] < 0:
                facts.add(f"{m}: biggest drop is into {name_of(down[0])}: {fmt(down[1], money)} "
                          f"({pct(down[1], down[2]):+.1f}%).", down[1], pct(down[1], down[2]))
        if len(pairs) >= 5:
            sd = statistics.pstdev(values)
            outliers = [(r, v) for r, v in pairs if sd and abs(v - mean) > 2 * sd]
            for r, v in outliers[:3]:
                facts.add(f"{m}: {name_of(r)} is an outlier at {fmt(v, money)} (average {fmt(mean, money)}).", v)
    return facts

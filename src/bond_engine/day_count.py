"""Exact Decimal day-count fraction implementations."""

from __future__ import annotations

import calendar
from datetime import date
from decimal import Decimal

from bond_engine.models import DayCountConvention


def _is_last_day_of_feb(d: date) -> bool:
    return d.month == 2 and d.day == (29 if calendar.isleap(d.year) else 28)


def year_fraction(
    start: date,
    end: date,
    convention: DayCountConvention,
    *,
    ref_start: date | None = None,
    ref_end: date | None = None,
    frequency: int = 2,
) -> Decimal:
    """Compute exact Decimal year fraction between start (inclusive) and end (exclusive)."""
    if end == start:
        return Decimal("0")
    if end < start:
        return -year_fraction(
            end,
            start,
            convention,
            ref_start=ref_start,
            ref_end=ref_end,
            frequency=frequency,
        )

    days = Decimal((end - start).days)

    if convention == DayCountConvention.ACT_360:
        return days / Decimal("360")

    if convention == DayCountConvention.ACT_365F:
        return days / Decimal("365")

    if convention == DayCountConvention.THIRTY_360_US:
        d1 = start.day
        d2 = end.day
        if _is_last_day_of_feb(start) and _is_last_day_of_feb(end):
            d2 = 30
        if _is_last_day_of_feb(start):
            d1 = 30
        if d2 == 31 and d1 >= 30:
            d2 = 30
        if d1 == 31:
            d1 = 30
        numerator = (
            360 * (end.year - start.year)
            + 30 * (end.month - start.month)
            + (d2 - d1)
        )
        return Decimal(numerator) / Decimal("360")

    if convention == DayCountConvention.THIRTY_E_360:
        d1 = min(start.day, 30)
        d2 = min(end.day, 30)
        numerator = (
            360 * (end.year - start.year)
            + 30 * (end.month - start.month)
            + (d2 - d1)
        )
        return Decimal(numerator) / Decimal("360")

    if convention == DayCountConvention.ACT_ACT_ISDA:
        if start.year == end.year:
            denom = Decimal("366" if calendar.isleap(start.year) else "365")
            return days / denom

        total = Decimal("0")
        cur = start
        for yr in range(start.year, end.year + 1):
            yr_end = min(end, date(yr + 1, 1, 1))
            yr_days = Decimal((yr_end - cur).days)
            denom = Decimal("366" if calendar.isleap(yr) else "365")
            total += yr_days / denom
            cur = yr_end
        return total

    if convention == DayCountConvention.ACT_ACT_ICMA:
        if ref_start is None or ref_end is None or frequency <= 0:
            return days / Decimal("365")
        ref_days = (ref_end - ref_start).days
        if ref_days <= 0:
            raise ValueError("ref_end must be strictly after ref_start for ACT/ACT_ICMA")
        return days / (Decimal(frequency) * Decimal(ref_days))

    raise ValueError(f"Unsupported DayCountConvention: {convention}")

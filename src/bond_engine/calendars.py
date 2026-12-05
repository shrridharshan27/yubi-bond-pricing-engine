"""Deterministic calendar, business-day roll, and EOM date arithmetic."""

from __future__ import annotations

import calendar
from datetime import date, timedelta

from bond_engine.models import BusinessDayConvention


def is_business_day(d: date, holidays: frozenset[date] = frozenset()) -> bool:
    """Return True if d is Monday-Friday and not in holidays."""
    return d.weekday() < 5 and d not in holidays


def adjust_date(
    d: date,
    convention: BusinessDayConvention,
    holidays: frozenset[date] = frozenset(),
) -> date:
    """Adjust a date according to the specified business-day convention."""
    if convention == BusinessDayConvention.UNADJUSTED:
        return d

    if is_business_day(d, holidays):
        return d

    if convention == BusinessDayConvention.FOLLOWING:
        cur = d
        while not is_business_day(cur, holidays):
            cur += timedelta(days=1)
        return cur

    if convention == BusinessDayConvention.PRECEDING:
        cur = d
        while not is_business_day(cur, holidays):
            cur -= timedelta(days=1)
        return cur

    if convention == BusinessDayConvention.MODIFIED_FOLLOWING:
        cur = d
        while not is_business_day(cur, holidays):
            cur += timedelta(days=1)
        if cur.month != d.month:
            cur = d
            while not is_business_day(cur, holidays):
                cur -= timedelta(days=1)
        return cur

    raise ValueError(f"Unsupported BusinessDayConvention: {convention}")


def add_business_days(
    d: date,
    n: int,
    holidays: frozenset[date] = frozenset(),
) -> date:
    """Advance (n >= 0) or rewind (n < 0) by n business days."""
    if n == 0:
        return d
    step = 1 if n > 0 else -1
    remaining = abs(n)
    cur = d
    while remaining > 0:
        cur += timedelta(days=step)
        if is_business_day(cur, holidays):
            remaining -= 1
    return cur


def last_day_of_month(year: int, month: int) -> int:
    """Return the last calendar day of (year, month)."""
    return calendar.monthrange(year, month)[1]


def is_end_of_month(d: date) -> bool:
    """Return True if d is the last calendar day of its month."""
    return d.day == last_day_of_month(d.year, d.month)


def add_months(d: date, months: int, preserve_eom: bool = False) -> date:
    """Add (or subtract) calendar months, optionally preserving end-of-month."""
    total_months = (d.year * 12 + (d.month - 1)) + months
    target_year = total_months // 12
    target_month = (total_months % 12) + 1
    max_day = last_day_of_month(target_year, target_month)
    if preserve_eom and is_end_of_month(d):
        target_day = max_day
    else:
        target_day = min(d.day, max_day)
    return date(target_year, target_month, target_day)

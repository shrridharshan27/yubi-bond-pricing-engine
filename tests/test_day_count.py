"""Unit and edge-case tests for exact Decimal day-count fractions."""

from datetime import date
from decimal import Decimal

import pytest

from bond_engine.day_count import year_fraction
from bond_engine.models import DayCountConvention


def test_act_360_and_act_365f() -> None:
    d1, d2 = date(2024, 1, 1), date(2024, 7, 1)  # 2024 is leap year: 31+29+31+30+31+30 = 182
    assert year_fraction(d1, d2, DayCountConvention.ACT_360) == Decimal("182") / Decimal("360")
    assert year_fraction(d1, d2, DayCountConvention.ACT_365F) == Decimal("182") / Decimal("365")


def test_act_act_isda_leap_year_boundary() -> None:
    d1, d2 = date(2024, 7, 1), date(2025, 7, 1)
    # 2024 has 184 days remaining (Jul 1 to Jan 1), 2025 has 181 days (Jan 1 to Jul 1)
    expected = Decimal("184") / Decimal("366") + Decimal("181") / Decimal("365")
    assert year_fraction(d1, d2, DayCountConvention.ACT_ACT_ISDA) == expected


def test_thirty_360_us_feb_eom_and_31st() -> None:
    # Feb 29 (leap year) to Mar 31 -> d1 becomes 30, d2 becomes 30 -> 30/360
    assert year_fraction(
        date(2024, 2, 29), date(2024, 3, 31), DayCountConvention.THIRTY_360_US
    ) == Decimal("30") / Decimal("360")

    # Jan 31 to Feb 28 (non-leap) -> d1=30, d2=28 -> 28/360
    assert year_fraction(
        date(2025, 1, 31), date(2025, 2, 28), DayCountConvention.THIRTY_360_US
    ) == Decimal("28") / Decimal("360")


def test_thirty_e_360() -> None:
    assert year_fraction(
        date(2025, 1, 31), date(2025, 3, 31), DayCountConvention.THIRTY_E_360
    ) == Decimal("60") / Decimal("360")


def test_act_act_icma_regular_and_stub() -> None:
    # Regular semi-annual period
    p_start, p_end = date(2025, 4, 15), date(2025, 10, 15)
    assert year_fraction(
        p_start,
        p_end,
        DayCountConvention.ACT_ACT_ICMA,
        ref_start=p_start,
        ref_end=p_end,
        frequency=2,
    ) == Decimal("0.5")

    # Sub-period additivity
    mid = date(2025, 7, 15)
    f1 = year_fraction(
        p_start, mid, DayCountConvention.ACT_ACT_ICMA, ref_start=p_start, ref_end=p_end, frequency=2
    )
    f2 = year_fraction(
        mid, p_end, DayCountConvention.ACT_ACT_ICMA, ref_start=p_start, ref_end=p_end, frequency=2
    )
    assert f1 + f2 == Decimal("0.5")


@pytest.mark.parametrize("conv", list(DayCountConvention))
def test_zero_and_antisymmetry(conv: DayCountConvention) -> None:
    d1, d2 = date(2026, 3, 15), date(2026, 9, 15)
    assert year_fraction(d1, d1, conv) == Decimal("0")
    assert year_fraction(d1, d2, conv) == -year_fraction(d2, d1, conv)

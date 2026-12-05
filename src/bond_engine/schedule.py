"""Deterministic fixed-income cash-flow schedule generator."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Callable

from bond_engine.calendars import add_months, adjust_date
from bond_engine.day_count import year_fraction
from bond_engine.models import (
    BondTermSheet,
    CashFlow,
    CouponFrequency,
    StubConvention,
)


def _generate_unadjusted_dates(term: BondTermSheet) -> list[date]:
    start = term.dated_date or term.issue_date
    end = term.maturity_date
    freq = term.frequency

    if freq == CouponFrequency.ZERO:
        return [start, end]

    step_months = 12 // freq.value

    if term.stub_convention in (
        StubConvention.NONE,
        StubConvention.SHORT_FIRST,
        StubConvention.LONG_FIRST,
    ):
        dates_rev: list[date] = [end]
        k = 1
        while True:
            prev_d = add_months(end, -k * step_months, preserve_eom=term.end_of_month)
            if prev_d <= start:
                break
            dates_rev.append(prev_d)
            k += 1
        if term.stub_convention == StubConvention.LONG_FIRST and len(dates_rev) > 1:
            # Merge the initial short stub with the following regular period
            if dates_rev[-1] > start:
                dates_rev.pop()
        dates_rev.append(start)
        dates_rev.reverse()
        return dates_rev

    # SHORT_LAST / LONG_LAST: roll forward from start
    dates_fwd: list[date] = [start]
    k = 1
    while True:
        next_d = add_months(start, k * step_months, preserve_eom=term.end_of_month)
        if next_d >= end:
            break
        dates_fwd.append(next_d)
        k += 1
    if term.stub_convention == StubConvention.LONG_LAST and len(dates_fwd) > 1:
        if dates_fwd[-1] < end:
            dates_fwd.pop()
    dates_fwd.append(end)
    return dates_fwd


def _effective_coupon_rate(term: BondTermSheet, period_start: date) -> Decimal:
    rate = term.coupon_rate
    if term.step_up_schedule:
        applicable = [
            s for s in term.step_up_schedule if s.effective_date <= period_start
        ]
        if applicable:
            rate = max(applicable, key=lambda s: s.effective_date).coupon_rate
    return rate


def generate_cash_flows(
    term: BondTermSheet,
    forward_rate_fn: Callable[[date, date], Decimal] | None = None,
) -> tuple[CashFlow, ...]:
    """Generate deterministic contractual cash flows for a BondTermSheet."""
    holidays = frozenset(term.holidays)
    unadj_dates = _generate_unadjusted_dates(term)
    bdc = term.business_day_convention
    freq_val = term.frequency.value if term.frequency != CouponFrequency.ZERO else 1
    step_months = 12 // freq_val

    remaining_notional = term.face_value
    amort_steps = sorted(term.amortization_schedule, key=lambda a: a.payment_date)
    used_amort_idx: set[int] = set()

    flows: list[CashFlow] = []
    num_periods = len(unadj_dates) - 1

    for idx in range(num_periods):
        u_start = unadj_dates[idx]
        u_end = unadj_dates[idx + 1]

        accrual_start = adjust_date(u_start, bdc, holidays) if idx > 0 else u_start
        accrual_end = adjust_date(u_end, bdc, holidays)
        payment_date = accrual_end

        if term.frequency == CouponFrequency.ZERO:
            dcf = year_fraction(accrual_start, accrual_end, term.day_count)
            flows.append(
                CashFlow(
                    payment_date=payment_date,
                    accrual_start=accrual_start,
                    accrual_end=accrual_end,
                    coupon_rate=Decimal("0"),
                    coupon_amount=Decimal("0"),
                    principal_amount=remaining_notional,
                    total_amount=remaining_notional,
                    year_fraction=dcf,
                    remaining_notional=Decimal("0"),
                )
            )
            remaining_notional = Decimal("0")
            break

        # ICMA reference period for stub handling
        ref_start = u_start
        ref_end = u_end
        if idx == 0 and term.stub_convention in (
            StubConvention.SHORT_FIRST,
            StubConvention.LONG_FIRST,
        ):
            ref_start = add_months(u_end, -step_months, preserve_eom=term.end_of_month)
        elif idx == num_periods - 1 and term.stub_convention in (
            StubConvention.SHORT_LAST,
            StubConvention.LONG_LAST,
        ):
            ref_end = add_months(u_start, step_months, preserve_eom=term.end_of_month)

        dcf = year_fraction(
            accrual_start,
            accrual_end,
            term.day_count,
            ref_start=ref_start,
            ref_end=ref_end,
            frequency=freq_val,
        )

        if term.floating_spread_bps is not None and forward_rate_fn is not None:
            fwd = forward_rate_fn(accrual_start, accrual_end)
            eff_rate = max(
                Decimal("0"), fwd + term.floating_spread_bps / Decimal("10000")
            )
        else:
            eff_rate = _effective_coupon_rate(term, u_start)

        coupon_amt = remaining_notional * eff_rate * dcf

        if amort_steps:
            principal_amt = Decimal("0")
            for a_idx, step in enumerate(amort_steps):
                if a_idx in used_amort_idx:
                    continue
                if step.payment_date <= u_end or idx == num_periods - 1:
                    principal_amt += term.face_value * (step.principal_pct / Decimal("100"))
                    used_amort_idx.add(a_idx)
            principal_amt = min(principal_amt, remaining_notional)
        else:
            principal_amt = remaining_notional if idx == num_periods - 1 else Decimal("0")

        new_notional = remaining_notional - principal_amt
        flows.append(
            CashFlow(
                payment_date=payment_date,
                accrual_start=accrual_start,
                accrual_end=accrual_end,
                coupon_rate=eff_rate,
                coupon_amount=coupon_amt,
                principal_amount=principal_amt,
                total_amount=coupon_amt + principal_amt,
                year_fraction=dcf,
                remaining_notional=new_notional,
            )
        )
        remaining_notional = new_notional

    return tuple(flows)

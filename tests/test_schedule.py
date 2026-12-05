"""Unit and edge-case tests for deterministic cash-flow schedule generation."""

from datetime import date
from decimal import Decimal

from bond_engine.models import (
    AmortizationStep,
    BondTermSheet,
    BusinessDayConvention,
    CouponFrequency,
    DayCountConvention,
    StepUpEntry,
    StubConvention,
)
from bond_engine.schedule import generate_cash_flows


def test_bullet_semi_annual_eom_preservation() -> None:
    term = BondTermSheet(
        instrument_id="EOM-TEST",
        issue_date=date(2025, 2, 28),
        maturity_date=date(2027, 2, 28),
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_ACT_ICMA,
        business_day_convention=BusinessDayConvention.UNADJUSTED,
        end_of_month=True,
    )
    flows = generate_cash_flows(term)
    assert len(flows) == 4
    assert [cf.payment_date for cf in flows] == [
        date(2025, 8, 31),
        date(2026, 2, 28),
        date(2026, 8, 31),
        date(2027, 2, 28),
    ]
    assert all(cf.coupon_amount == Decimal("30") for cf in flows)
    assert flows[-1].principal_amount == Decimal("1000")
    assert flows[-1].remaining_notional == Decimal("0")


def test_amortizing_schedule_reduces_notional_and_coupons() -> None:
    term = BondTermSheet(
        instrument_id="AMORT-TEST",
        issue_date=date(2026, 1, 1),
        maturity_date=date(2028, 1, 1),
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0.10"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
        business_day_convention=BusinessDayConvention.UNADJUSTED,
        amortization_schedule=(
            AmortizationStep(payment_date=date(2027, 1, 1), principal_pct=Decimal("40")),
            AmortizationStep(payment_date=date(2028, 1, 1), principal_pct=Decimal("60")),
        ),
    )
    flows = generate_cash_flows(term)
    assert len(flows) == 2
    assert flows[0].coupon_amount == Decimal("100")
    assert flows[0].principal_amount == Decimal("400")
    assert flows[0].remaining_notional == Decimal("600")
    assert flows[1].coupon_amount == Decimal("60")
    assert flows[1].principal_amount == Decimal("600")
    assert flows[1].remaining_notional == Decimal("0")


def test_step_up_and_stub_conventions() -> None:
    term_short = BondTermSheet(
        instrument_id="STUB-SHORT",
        issue_date=date(2026, 2, 1),
        maturity_date=date(2027, 6, 1),
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0.05"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_ACT_ICMA,
        business_day_convention=BusinessDayConvention.UNADJUSTED,
        stub_convention=StubConvention.SHORT_FIRST,
        step_up_schedule=(StepUpEntry(effective_date=date(2026, 12, 1), coupon_rate=Decimal("0.08")),),
    )
    flows_short = generate_cash_flows(term_short)
    assert len(flows_short) == 3  # Feb1-Jun1 (stub), Jun1-Dec1, Dec1-Jun1
    assert flows_short[0].coupon_rate == Decimal("0.05")
    assert flows_short[2].coupon_rate == Decimal("0.08")

    term_long = term_short.model_copy(update={"stub_convention": StubConvention.LONG_FIRST})
    flows_long = generate_cash_flows(term_long)
    assert len(flows_long) == 2  # Feb1-Dec1 (long stub), Dec1-Jun1


def test_business_day_roll_holiday_and_weekend() -> None:
    # 2026-07-04 is Saturday -> FOLLOWING rolls to Monday 2026-07-06; if 07-06 is holiday -> 07-07
    term = BondTermSheet(
        instrument_id="HOL-TEST",
        issue_date=date(2025, 7, 4),
        maturity_date=date(2026, 7, 4),
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0.05"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.ACT_365F,
        business_day_convention=BusinessDayConvention.FOLLOWING,
        holidays=(date(2026, 7, 6),),
    )
    flows = generate_cash_flows(term)
    assert flows[0].payment_date == date(2026, 7, 7)

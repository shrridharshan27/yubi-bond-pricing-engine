"""Unit and integration tests for BondPricer, YTM/YTW/Z-spread solvers, and API."""

from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from bond_engine.api import app
from bond_engine.models import (
    BondTermSheet,
    BusinessDayConvention,
    CallScheduleEntry,
    CouponFrequency,
    DayCountConvention,
    MarketDataSnapshot,
    YieldCurvePoint,
)
from bond_engine.pricer import BondPricer, price_from_yield
from bond_engine.schedule import generate_cash_flows


def test_par_bond_parity_and_ytm_round_trip() -> None:
    # 6% semi-annual bond trading at clean price 100.00 on coupon date -> YTM == 6.000000%
    term = BondTermSheet(
        instrument_id="PAR-6PCT",
        issue_date=date(2025, 1, 15),
        maturity_date=date(2030, 1, 15),
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0.06"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
        business_day_convention=BusinessDayConvention.UNADJUSTED,
        settlement_days=0,
    )
    market = MarketDataSnapshot(
        valuation_date=date(2026, 1, 15),
        settlement_date=date(2026, 1, 15),
        yield_curve=(
            YieldCurvePoint(tenor_years=Decimal("1"), rate=Decimal("0.05")),
            YieldCurvePoint(tenor_years=Decimal("5"), rate=Decimal("0.06")),
        ),
        market_clean_price=Decimal("100.0"),
    )
    pricer = BondPricer()
    res = pricer.price(term, market)
    assert res.accrued_interest_pct == Decimal("0")
    assert abs(res.ytm - Decimal("0.06")) < Decimal("1e-7")

    # Round-trip: price_from_yield(ytm) == dirty_price_amount
    reconstructed = price_from_yield(term, res.cash_flows, res.settlement_date, res.ytm)
    assert abs(reconstructed - res.dirty_price_amount) < Decimal("1e-5")


def test_z_spread_round_trip() -> None:
    term = BondTermSheet(
        instrument_id="ZSPD-TEST",
        issue_date=date(2025, 6, 1),
        maturity_date=date(2030, 6, 1),
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0.075"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_365F,
        settlement_days=0,
    )
    market = MarketDataSnapshot(
        valuation_date=date(2026, 12, 1),
        settlement_date=date(2026, 12, 1),
        yield_curve=(
            YieldCurvePoint(tenor_years=Decimal("1"), rate=Decimal("0.055")),
            YieldCurvePoint(tenor_years=Decimal("5"), rate=Decimal("0.062")),
        ),
        credit_spread_bps=Decimal("125"),
    )
    res = BondPricer().price(term, market)
    assert res.z_spread_bps is not None
    assert abs(res.z_spread_bps - Decimal("125")) < Decimal("0.01")


def test_callable_bond_yield_to_worst() -> None:
    # High-coupon bond priced at premium 108 -> callable at 100 in 2028 -> YTW < YTM
    term = BondTermSheet(
        instrument_id="CALL-YTW",
        issue_date=date(2025, 1, 1),
        maturity_date=date(2032, 1, 1),
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0.10"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
        business_day_convention=BusinessDayConvention.UNADJUSTED,
        settlement_days=0,
        call_schedule=(
            CallScheduleEntry(call_date=date(2028, 1, 1), call_price_pct=Decimal("100")),
            CallScheduleEntry(call_date=date(2030, 1, 1), call_price_pct=Decimal("100")),
        ),
    )
    market = MarketDataSnapshot(
        valuation_date=date(2026, 1, 1),
        settlement_date=date(2026, 1, 1),
        yield_curve=(YieldCurvePoint(tenor_years=Decimal("5"), rate=Decimal("0.05")),),
        market_clean_price=Decimal("108.0"),
    )
    res = BondPricer().price(term, market)
    assert res.ytw is not None
    assert res.ytw < res.ytm
    assert res.worst_call_date == date(2028, 1, 1)


def test_ex_dividend_negative_accrued() -> None:
    term = BondTermSheet(
        instrument_id="EXDIV-TEST",
        issue_date=date(2025, 1, 1),
        maturity_date=date(2028, 1, 1),
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0.08"),
        frequency=CouponFrequency.SEMI_ANNUAL,
        day_count=DayCountConvention.ACT_365F,
        business_day_convention=BusinessDayConvention.UNADJUSTED,
        ex_dividend_days=7,
        settlement_days=0,
    )
    market = MarketDataSnapshot(
        valuation_date=date(2026, 6, 28),
        settlement_date=date(2026, 6, 28),  # 3 days before Jul 1 coupon -> ex-dividend!
        yield_curve=(YieldCurvePoint(tenor_years=Decimal("2"), rate=Decimal("0.06")),),
    )
    res = BondPricer().price(term, market)
    assert res.accrued_interest_amount < Decimal("0")
    assert res.dirty_price_amount < res.clean_price_amount


def test_negative_yield_convergence() -> None:
    term = BondTermSheet(
        instrument_id="NEG-YIELD",
        issue_date=date(2025, 1, 1),
        maturity_date=date(2028, 1, 1),
        face_value=Decimal("1000"),
        coupon_rate=Decimal("0.01"),
        frequency=CouponFrequency.ANNUAL,
        day_count=DayCountConvention.THIRTY_360_US,
        business_day_convention=BusinessDayConvention.UNADJUSTED,
        settlement_days=0,
    )
    market = MarketDataSnapshot(
        valuation_date=date(2026, 1, 1),
        settlement_date=date(2026, 1, 1),
        yield_curve=(YieldCurvePoint(tenor_years=Decimal("2"), rate=Decimal("-0.005")),),
        market_clean_price=Decimal("103.5"),
    )
    res = BondPricer().price(term, market)
    assert res.ytm < Decimal("0")
    flows = generate_cash_flows(term)
    future = tuple(cf for cf in flows if cf.payment_date > res.settlement_date)
    reconstructed = price_from_yield(term, future, res.settlement_date, res.ytm)
    assert abs(reconstructed - res.dirty_price_amount) < Decimal("1e-5")


def test_fastapi_endpoints() -> None:
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    payload = {
        "term_sheet": {
            "instrument_id": "API-BOND-1",
            "issue_date": "2025-01-15",
            "maturity_date": "2030-01-15",
            "face_value": "1000",
            "coupon_rate": "0.07",
            "frequency": 2,
            "day_count": "ACT/ACT_ICMA",
        },
        "market_data": {
            "valuation_date": "2026-12-05",
            "yield_curve": [{"tenor_years": "5.0", "rate": "0.065"}],
        },
    }
    resp = client.post("/v1/price", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert data["instrument_id"] == "API-BOND-1"
    assert Decimal(data["clean_price_pct"]) > Decimal("100")

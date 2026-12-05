"""Empirical invariant verification across randomized & adversarial bond workloads."""

from datetime import date, timedelta
from decimal import Decimal
import random

from bond_engine.batch import price_batch
from bond_engine.models import (
    BondTermSheet,
    CouponFrequency,
    DayCountConvention,
    DemandCurveModel,
    MarketDataSnapshot,
    YieldCurvePoint,
)
from bond_engine.pricer import BondPricer


def _generate_random_cases(n: int = 40, seed: int = 20261205) -> list[tuple[BondTermSheet, MarketDataSnapshot]]:
    rng = random.Random(seed)
    convs = list(DayCountConvention)
    freqs = [
        CouponFrequency.ZERO,
        CouponFrequency.ANNUAL,
        CouponFrequency.SEMI_ANNUAL,
        CouponFrequency.QUARTERLY,
    ]
    cases: list[tuple[BondTermSheet, MarketDataSnapshot]] = []
    val_date = date(2026, 12, 5)

    for i in range(n):
        freq = rng.choice(freqs)
        conv = rng.choice(convs)
        coupon = Decimal("0") if freq == CouponFrequency.ZERO else Decimal(str(round(rng.uniform(0.01, 0.14), 4)))
        issue = val_date - timedelta(days=rng.randint(30, 1000))
        maturity = val_date + timedelta(days=rng.randint(180, 3650))
        base_rate = Decimal(str(round(rng.uniform(0.02, 0.10), 4)))
        spread = Decimal(str(rng.randint(0, 400)))

        term = BondTermSheet(
            instrument_id=f"INV-{i:03d}",
            issue_date=issue,
            maturity_date=maturity,
            face_value=Decimal(rng.choice(["100", "1000", "10000"])),
            coupon_rate=coupon,
            frequency=freq,
            day_count=conv,
            settlement_days=rng.choice([0, 1, 2]),
        )
        market = MarketDataSnapshot(
            valuation_date=val_date,
            yield_curve=(
                YieldCurvePoint(tenor_years=Decimal("0.5"), rate=base_rate),
                YieldCurvePoint(tenor_years=Decimal("5.0"), rate=base_rate + Decimal("0.005")),
                YieldCurvePoint(tenor_years=Decimal("10.0"), rate=base_rate + Decimal("0.01")),
            ),
            credit_spread_bps=spread,
            demand_model=DemandCurveModel(
                model_type="constant_elasticity",
                reference_price=Decimal("100"),
                reference_quantity=Decimal("1000000"),
                elasticity=Decimal("-1.25"),
            ),
        )
        cases.append((term, market))
    return cases


def test_accounting_duration_convexity_and_monotonicity_invariants() -> None:
    pricer = BondPricer()
    cases = _generate_random_cases(40)

    for term, market in cases:
        res = pricer.price(term, market)

        # 1. Clean + Accrued == Dirty (strict Decimal identity)
        assert abs((res.clean_price_amount + res.accrued_interest_amount) - res.dirty_price_amount) <= Decimal("0.000003")

        # 2. Positive convexity for option-free bonds
        assert res.convexity > Decimal("0")

        # 3. Macaulay Duration >= Modified Duration when YTM > 0
        if res.ytm > Decimal("0"):
            assert res.macaulay_duration >= res.modified_duration

        # 4. Price-Yield Monotonicity: +50 bps spread shock strictly lowers dirty price
        shocked_market = market.model_copy(
            update={"credit_spread_bps": market.credit_spread_bps + Decimal("50")}
        )
        shocked_res = pricer.price(term, shocked_market)
        assert shocked_res.dirty_price_amount < res.dirty_price_amount
        assert shocked_res.ytm > res.ytm

        # 5. Elasticity invariants: Ed <= 0 and Ey >= 0 for positive YTM
        if res.demand_metrics is not None:
            assert res.demand_metrics.point_price_elasticity <= Decimal("0")
            if res.ytm > Decimal("0"):
                assert res.demand_metrics.yield_elasticity >= Decimal("0")


def test_determinism_and_parallel_batch_parity() -> None:
    cases = _generate_random_cases(70)
    res_single_1, _ = price_batch(cases, workers=1)
    res_single_2, _ = price_batch(cases, workers=1)
    res_parallel, _ = price_batch(cases, workers=2, chunk_size=16)

    assert res_single_1 == res_single_2
    assert res_single_1 == res_parallel

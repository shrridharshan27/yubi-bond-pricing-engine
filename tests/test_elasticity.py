"""Tests for price elasticity of demand and revenue-optimal pricing."""

from decimal import Decimal

from bond_engine.elasticity import compute_elasticity_metrics
from bond_engine.models import DemandCurveModel


def test_constant_elasticity_exactness() -> None:
    model = DemandCurveModel(
        model_type="constant_elasticity",
        reference_price=Decimal("100"),
        reference_quantity=Decimal("1000000"),
        elasticity=Decimal("-1.5"),
    )
    res = compute_elasticity_metrics(
        price_pct=Decimal("100"),
        ytm=Decimal("0.07"),
        modified_duration=Decimal("4.5"),
        model=model,
    )
    assert res.predicted_quantity == Decimal("1000000.00")
    assert res.point_price_elasticity == Decimal("-1.500000")
    # Yield elasticity = -1.5 * (-4.5 * 0.07) = +0.4725
    assert res.yield_elasticity == Decimal("0.472500")
    assert res.marginal_revenue < Decimal("0")


def test_linear_demand_optimal_price_at_unit_elasticity() -> None:
    model = DemandCurveModel(
        model_type="linear",
        reference_price=Decimal("100"),
        reference_quantity=Decimal("1000000"),
        slope=Decimal("15000"),
    )
    res = compute_elasticity_metrics(
        price_pct=Decimal("100"),
        ytm=Decimal("0.06"),
        modified_duration=Decimal("5.0"),
        model=model,
    )
    # P* = (1000000 + 15000 * 100) / (2 * 15000) = 2500000 / 30000 = 83.333333
    assert abs(res.optimal_price_pct - Decimal("83.333333")) < Decimal("0.0001")
    opt_res = compute_elasticity_metrics(
        price_pct=res.optimal_price_pct,
        ytm=Decimal("0.06"),
        modified_duration=Decimal("5.0"),
        model=model,
    )
    assert abs(opt_res.point_price_elasticity - Decimal("-1")) < Decimal("0.0001")


def test_logistic_demand_optimal_price_unit_elasticity() -> None:
    model = DemandCurveModel(
        model_type="logistic",
        reference_price=Decimal("100"),
        reference_quantity=Decimal("1000000"),
        max_quantity=Decimal("2000000"),
        steepness=Decimal("0.20"),
    )
    res = compute_elasticity_metrics(
        price_pct=Decimal("100"),
        ytm=Decimal("0.07"),
        modified_duration=Decimal("3.0"),
        model=model,
    )
    assert res.point_price_elasticity < Decimal("0")
    opt_res = compute_elasticity_metrics(
        price_pct=res.optimal_price_pct,
        ytm=Decimal("0.07"),
        modified_duration=Decimal("3.0"),
        model=model,
    )
    assert abs(opt_res.point_price_elasticity - Decimal("-1")) < Decimal("0.001")

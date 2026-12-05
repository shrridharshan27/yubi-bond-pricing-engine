"""Price elasticity of demand and primary/secondary clearing analytics."""

from __future__ import annotations

from decimal import Decimal, localcontext

from bond_engine.models import DemandCurveModel, DemandElasticityResult


def _evaluate_demand_and_deriv(
    price_pct: Decimal, model: DemandCurveModel
) -> tuple[Decimal, Decimal]:
    """Return (Q(P), dQ/dP) for the configured demand curve."""
    with localcontext() as ctx:
        ctx.prec = 28
        p = price_pct
        p0 = model.reference_price
        q0 = model.reference_quantity

        if model.model_type == "constant_elasticity":
            eps = model.elasticity
            ratio = p / p0
            # ratio^eps = exp(eps * ln(ratio))
            q = q0 * (eps * ratio.ln()).exp()
            dq_dp = eps * q / p
            return q, dq_dp

        if model.model_type == "linear":
            b = model.slope
            q_raw = q0 - b * (p - p0)
            if q_raw <= Decimal("0"):
                return Decimal("0"), Decimal("0")
            return q_raw, -b

        if model.model_type == "logistic":
            q_max = model.max_quantity
            k = model.steepness
            exp_term = (k * (p - p0)).exp()
            q = q_max / (Decimal("1") + exp_term)
            dq_dp = -k * q * (Decimal("1") - q / q_max)
            return q, dq_dp

        raise ValueError(f"Unsupported demand model_type: {model.model_type}")


def _find_optimal_price(model: DemandCurveModel) -> tuple[Decimal, Decimal]:
    """Find revenue-maximizing price_pct within [0.5 * P0, 1.5 * P0]."""
    with localcontext() as ctx:
        ctx.prec = 28
        p0 = model.reference_price

        if model.model_type == "linear":
            b = model.slope
            p_star = (model.reference_quantity + b * p0) / (Decimal("2") * b)
            p_star = max(p0 * Decimal("0.5"), min(p0 * Decimal("1.5"), p_star))
            q_star, _ = _evaluate_demand_and_deriv(p_star, model)
            return p_star, q_star

        if model.model_type == "constant_elasticity":
            # For constant elasticity, revenue is monotonic in P:
            # if |eps| < 1, higher P maximizes revenue; if |eps| > 1, lower P maximizes revenue.
            lo = p0 * Decimal("0.85")
            hi = p0 * Decimal("1.15")
            if model.elasticity > Decimal("-1"):
                q_hi, _ = _evaluate_demand_and_deriv(hi, model)
                return hi, q_hi
            if model.elasticity < Decimal("-1"):
                q_lo, _ = _evaluate_demand_and_deriv(lo, model)
                return lo, q_lo
            q0, _ = _evaluate_demand_and_deriv(p0, model)
            return p0, q0

        # Logistic: solve 1 + E_d(P) = 0 by bisection on [0.5*P0, 1.5*P0]
        lo = p0 * Decimal("0.5")
        hi = p0 * Decimal("1.5")

        def mr_sign(p: Decimal) -> Decimal:
            q, dq_dp = _evaluate_demand_and_deriv(p, model)
            if q <= Decimal("0"):
                return Decimal("-1")
            ed = (p / q) * dq_dp
            return Decimal("1") + ed

        if mr_sign(lo) <= Decimal("0"):
            q_lo, _ = _evaluate_demand_and_deriv(lo, model)
            return lo, q_lo
        if mr_sign(hi) >= Decimal("0"):
            q_hi, _ = _evaluate_demand_and_deriv(hi, model)
            return hi, q_hi

        for _ in range(60):
            mid = (lo + hi) / Decimal("2")
            if mr_sign(mid) > Decimal("0"):
                lo = mid
            else:
                hi = mid
        p_star = (lo + hi) / Decimal("2")
        q_star, _ = _evaluate_demand_and_deriv(p_star, model)
        return p_star, q_star


def compute_elasticity_metrics(
    price_pct: Decimal,
    ytm: Decimal,
    modified_duration: Decimal,
    model: DemandCurveModel,
) -> DemandElasticityResult:
    """Compute demand, point price elasticity, yield elasticity, and optimal price."""
    with localcontext() as ctx:
        ctx.prec = 28
        q, dq_dp = _evaluate_demand_and_deriv(price_pct, model)
        if q > Decimal("0"):
            ed = (price_pct / q) * dq_dp
        else:
            ed = Decimal("0")

        # Chain rule: E_y = E_d * (-D_mod * y)
        yield_elasticity = ed * (-modified_duration * ytm)
        gross_proceeds = (price_pct / Decimal("100")) * q
        marginal_revenue = (q / Decimal("100")) * (Decimal("1") + ed)
        opt_p, opt_q = _find_optimal_price(model)

        return DemandElasticityResult(
            evaluated_price_pct=price_pct.quantize(Decimal("0.000001")),
            predicted_quantity=q.quantize(Decimal("0.01")),
            point_price_elasticity=ed.quantize(Decimal("0.000001")),
            yield_elasticity=yield_elasticity.quantize(Decimal("0.000001")),
            gross_proceeds=gross_proceeds.quantize(Decimal("0.01")),
            marginal_revenue=marginal_revenue.quantize(Decimal("0.01")),
            optimal_price_pct=opt_p.quantize(Decimal("0.000001")),
            optimal_quantity=opt_q.quantize(Decimal("0.01")),
        )

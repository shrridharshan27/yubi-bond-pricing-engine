"""Deterministic Decimal bond pricing, yield, risk, and Z-spread engine."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, localcontext

from bond_engine.calendars import add_business_days
from bond_engine.curves import YieldCurve
from bond_engine.day_count import year_fraction
from bond_engine.elasticity import compute_elasticity_metrics
from bond_engine.models import (
    BondTermSheet,
    CashFlow,
    CouponFrequency,
    DayCountConvention,
    MarketDataSnapshot,
    PricingResult,
)
from bond_engine.schedule import generate_cash_flows


def _compute_accrued_interest(
    term: BondTermSheet,
    cash_flows: tuple[CashFlow, ...],
    settlement_date: date,
) -> tuple[Decimal, bool]:
    """Return (accrued_interest_amount, exclude_next_coupon_for_ex_div)."""
    if term.frequency == CouponFrequency.ZERO or not cash_flows:
        return Decimal("0"), False

    freq_val = term.frequency.value
    for cf in cash_flows:
        if cf.accrual_start <= settlement_date < cf.payment_date:
            notional = cf.remaining_notional + cf.principal_amount
            if (
                term.ex_dividend_days > 0
                and (cf.payment_date - settlement_date).days <= term.ex_dividend_days
            ):
                rem_dcf = year_fraction(
                    settlement_date,
                    cf.payment_date,
                    term.day_count,
                    ref_start=cf.accrual_start,
                    ref_end=cf.accrual_end,
                    frequency=freq_val,
                )
                return -(notional * cf.coupon_rate * rem_dcf), True

            acc_dcf = year_fraction(
                cf.accrual_start,
                settlement_date,
                term.day_count,
                ref_start=cf.accrual_start,
                ref_end=cf.accrual_end,
                frequency=freq_val,
            )
            return notional * cf.coupon_rate * acc_dcf, False

    return Decimal("0"), False


def _period_exponents(
    term: BondTermSheet,
    future_flows: tuple[CashFlow, ...],
    settlement_date: date,
) -> tuple[int, list[Decimal]]:
    """Compute compounding frequency m and fractional period exponents n_k."""
    m = term.frequency.value if term.frequency != CouponFrequency.ZERO else 2
    if not future_flows:
        return m, []

    if term.frequency == CouponFrequency.ZERO:
        t_years = year_fraction(settlement_date, future_flows[0].payment_date, term.day_count)
        return m, [t_years * Decimal(m)]

    first = future_flows[0]
    if settlement_date <= first.accrual_start:
        w = year_fraction(
            settlement_date,
            first.payment_date,
            term.day_count,
            ref_start=first.accrual_start,
            ref_end=first.accrual_end,
            frequency=m,
        ) * Decimal(m)
    else:
        total_days = (first.payment_date - first.accrual_start).days
        rem_days = (first.payment_date - settlement_date).days
        w = (
            Decimal(rem_days) / Decimal(total_days)
            if total_days > 0
            else Decimal("1")
        )

    exponents = [w + Decimal(k) for k in range(len(future_flows))]
    return m, exponents


def price_from_yield(
    term: BondTermSheet,
    future_flows: tuple[CashFlow, ...],
    settlement_date: date,
    ytm: Decimal,
) -> Decimal:
    """Compute dirty price amount from periodic yield ytm."""
    m, exponents = _period_exponents(term, future_flows, settlement_date)
    with localcontext() as ctx:
        ctx.prec = 28
        base = Decimal("1") + ytm / Decimal(m)
        if base <= Decimal("0"):
            raise ValueError("1 + ytm/m must be positive")
        ln_base = base.ln()
        total = Decimal("0")
        for cf, n_k in zip(future_flows, exponents):
            df = (-n_k * ln_base).exp()
            total += cf.total_amount * df
        return total


def _price_and_deriv_from_yield(
    future_flows: tuple[CashFlow, ...],
    m: int,
    exponents: list[Decimal],
    ytm: Decimal,
) -> tuple[Decimal, Decimal]:
    """Return (P(y), dP/dy) for Newton-Raphson."""
    with localcontext() as ctx:
        ctx.prec = 28
        base = Decimal("1") + ytm / Decimal(m)
        ln_base = base.ln()
        price = Decimal("0")
        dprice = Decimal("0")
        inv_m_base = Decimal("1") / (Decimal(m) * base)
        for cf, n_k in zip(future_flows, exponents):
            df = (-n_k * ln_base).exp()
            pv = cf.total_amount * df
            price += pv
            dprice -= n_k * pv * inv_m_base
        return price, dprice


def solve_ytm(
    term: BondTermSheet,
    future_flows: tuple[CashFlow, ...],
    settlement_date: date,
    target_dirty_amount: Decimal,
) -> Decimal:
    """Solve for YTM using safeguarded Newton-Raphson with bisection fallback."""
    m, exponents = _period_exponents(term, future_flows, settlement_date)
    if not future_flows:
        return Decimal("0")

    with localcontext() as ctx:
        ctx.prec = 28
        lo = Decimal("-0.45") * Decimal(m) + Decimal("0.01")
        if lo <= -Decimal(m):
            lo = -Decimal(m) + Decimal("0.001")
        hi = Decimal("5.0")
        tol = Decimal("1e-12") * term.face_value

        # Ensure bracket
        f_lo = _price_and_deriv_from_yield(future_flows, m, exponents, lo)[0] - target_dirty_amount
        f_hi = _price_and_deriv_from_yield(future_flows, m, exponents, hi)[0] - target_dirty_amount
        while f_hi > Decimal("0") and hi < Decimal("50"):
            hi *= Decimal("2")
            f_hi = _price_and_deriv_from_yield(future_flows, m, exponents, hi)[0] - target_dirty_amount

        if f_lo * f_hi > Decimal("0"):
            # Fallback to coupon rate if unbracketed
            return term.coupon_rate

        y = max(lo + Decimal("0.0001"), min(hi - Decimal("0.0001"), term.coupon_rate))
        for _ in range(100):
            p_val, dp_val = _price_and_deriv_from_yield(future_flows, m, exponents, y)
            f_val = p_val - target_dirty_amount
            if abs(f_val) <= tol or abs(hi - lo) <= Decimal("1e-13"):
                return y

            if f_val > Decimal("0"):
                lo = y
            else:
                hi = y

            if abs(dp_val) > Decimal("1e-18"):
                y_new = y - f_val / dp_val
                if lo < y_new < hi:
                    y = y_new
                    continue
            y = (lo + hi) / Decimal("2")

        return y


def _curve_dirty_price(
    future_flows: tuple[CashFlow, ...],
    curve: YieldCurve,
    valuation_date: date,
    settlement_date: date,
) -> Decimal:
    """Discount future cash flows from payment_date to settlement_date via curve."""
    with localcontext() as ctx:
        ctx.prec = 28
        t_settle = max(
            Decimal("0"),
            year_fraction(valuation_date, settlement_date, DayCountConvention.ACT_365F),
        )
        df_settle = curve.discount_factor(t_settle)
        total = Decimal("0")
        for cf in future_flows:
            t_pay = year_fraction(valuation_date, cf.payment_date, DayCountConvention.ACT_365F)
            df_pay = curve.discount_factor(t_pay)
            total += cf.total_amount * (df_pay / df_settle)
        return total


def _solve_z_spread_bps(
    future_flows: tuple[CashFlow, ...],
    base_curve: YieldCurve,
    valuation_date: date,
    settlement_date: date,
    target_dirty_amount: Decimal,
) -> Decimal | None:
    """Solve for constant Z-spread (bps) matching target_dirty_amount."""
    if not future_flows:
        return None
    with localcontext() as ctx:
        ctx.prec = 28
        lo = Decimal("-5000")
        hi = Decimal("10000")
        f_lo = _curve_dirty_price(future_flows, base_curve.shifted(lo), valuation_date, settlement_date) - target_dirty_amount
        f_hi = _curve_dirty_price(future_flows, base_curve.shifted(hi), valuation_date, settlement_date) - target_dirty_amount
        if f_lo * f_hi > Decimal("0"):
            return None

        for _ in range(80):
            mid = (lo + hi) / Decimal("2")
            f_mid = _curve_dirty_price(future_flows, base_curve.shifted(mid), valuation_date, settlement_date) - target_dirty_amount
            if abs(f_mid) < Decimal("1e-10") or abs(hi - lo) < Decimal("1e-6"):
                return mid
            if f_mid > Decimal("0"):
                lo = mid
            else:
                hi = mid
        return (lo + hi) / Decimal("2")


def _compute_duration_convexity(
    future_flows: tuple[CashFlow, ...],
    m: int,
    exponents: list[Decimal],
    ytm: Decimal,
    dirty_amount: Decimal,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return (macaulay_duration, modified_duration, convexity)."""
    if dirty_amount <= Decimal("0") or not future_flows:
        return Decimal("0"), Decimal("0"), Decimal("0")
    with localcontext() as ctx:
        ctx.prec = 28
        base = Decimal("1") + ytm / Decimal(m)
        ln_base = base.ln()
        mac_num = Decimal("0")
        conv_num = Decimal("0")
        m_dec = Decimal(m)
        for cf, n_k in zip(future_flows, exponents):
            df = (-n_k * ln_base).exp()
            pv = cf.total_amount * df
            mac_num += (n_k / m_dec) * pv
            conv_num += (n_k * (n_k + Decimal("1")) / (m_dec * m_dec)) * pv

        mac_dur = mac_num / dirty_amount
        mod_dur = mac_dur / base
        convexity = conv_num / (dirty_amount * base * base)
        return mac_dur, mod_dur, convexity


class BondPricer:
    """Stateless, deterministic fixed-income pricing and risk engine."""

    def price(self, term: BondTermSheet, market: MarketDataSnapshot) -> PricingResult:
        """Price a single BondTermSheet against a MarketDataSnapshot."""
        holidays = frozenset(term.holidays)
        settlement_date = market.settlement_date or add_business_days(
            market.valuation_date, term.settlement_days, holidays
        )
        if settlement_date >= term.maturity_date:
            raise ValueError(
                f"Instrument {term.instrument_id} settles on or after maturity ({settlement_date} >= {term.maturity_date})"
            )

        base_curve = YieldCurve(market.yield_curve, spread_bps=Decimal("0"))
        full_curve = YieldCurve(market.yield_curve, spread_bps=market.credit_spread_bps)

        fwd_fn = (
            (lambda d1, d2: full_curve.forward_rate(d1, d2, market.valuation_date, term.day_count))
            if term.floating_spread_bps is not None
            else None
        )
        all_flows = generate_cash_flows(term, forward_rate_fn=fwd_fn)

        accrued_amt, exclude_next = _compute_accrued_interest(term, all_flows, settlement_date)
        future_flows = tuple(cf for cf in all_flows if cf.payment_date > settlement_date)
        if exclude_next and len(future_flows) > 1:
            # Strip the next coupon (notional principal if any stays)
            first = future_flows[0]
            stripped_first = first.model_copy(
                update={"coupon_amount": Decimal("0"), "total_amount": first.principal_amount}
            )
            future_flows = (stripped_first, *future_flows[1:])

        model_dirty_amt = _curve_dirty_price(
            future_flows, full_curve, market.valuation_date, settlement_date
        )
        model_clean_amt = model_dirty_amt - accrued_amt

        if market.market_clean_price is not None:
            eval_clean_amt = (market.market_clean_price / Decimal("100")) * term.face_value
            eval_dirty_amt = eval_clean_amt + accrued_amt
        else:
            eval_clean_amt = model_clean_amt
            eval_dirty_amt = model_dirty_amt

        with localcontext() as ctx:
            ctx.prec = 28
            scale = Decimal("100") / term.face_value
            clean_pct = eval_clean_amt * scale
            dirty_pct = eval_dirty_amt * scale
            accrued_pct = accrued_amt * scale

            ytm = solve_ytm(term, future_flows, settlement_date, eval_dirty_amt)
            m, exponents = _period_exponents(term, future_flows, settlement_date)
            mac_dur, mod_dur, convexity = _compute_duration_convexity(
                future_flows, m, exponents, ytm, eval_dirty_amt
            )

            # Effective duration & DV01 via +/- 1 bp parallel curve shift
            p_down = _curve_dirty_price(
                future_flows, full_curve.shifted(Decimal("-1")), market.valuation_date, settlement_date
            )
            p_up = _curve_dirty_price(
                future_flows, full_curve.shifted(Decimal("1")), market.valuation_date, settlement_date
            )
            dy = Decimal("0.0001")
            eff_dur = (
                (p_down - p_up) / (Decimal("2") * model_dirty_amt * dy)
                if model_dirty_amt > Decimal("0")
                else Decimal("0")
            )
            dv01_per_100 = ((p_down - p_up) / Decimal("2")) * scale

            # Yield-to-Worst across call schedule
            ytw: Decimal | None = None
            worst_call_date: date | None = None
            if term.call_schedule:
                best_yield = ytm
                for call_entry in term.call_schedule:
                    if call_entry.call_date <= settlement_date or call_entry.call_date >= term.maturity_date:
                        continue
                    call_flows = self._truncate_for_call(
                        term, future_flows, call_entry.call_date, call_entry.call_price_pct
                    )
                    if call_flows:
                        ytc = solve_ytm(term, call_flows, settlement_date, eval_dirty_amt)
                        if ytc < best_yield:
                            best_yield = ytc
                            worst_call_date = call_entry.call_date
                ytw = best_yield

            z_spread_bps = _solve_z_spread_bps(
                future_flows, base_curve, market.valuation_date, settlement_date, eval_dirty_amt
            )

            demand_metrics = (
                compute_elasticity_metrics(clean_pct, ytm, mod_dur, market.demand_model)
                if market.demand_model is not None
                else None
            )

        return PricingResult(
            instrument_id=term.instrument_id,
            valuation_date=market.valuation_date,
            settlement_date=settlement_date,
            clean_price_pct=clean_pct.quantize(Decimal("0.000001")),
            dirty_price_pct=dirty_pct.quantize(Decimal("0.000001")),
            accrued_interest_pct=accrued_pct.quantize(Decimal("0.000001")),
            clean_price_amount=eval_clean_amt.quantize(Decimal("0.000001")),
            dirty_price_amount=eval_dirty_amt.quantize(Decimal("0.000001")),
            accrued_interest_amount=accrued_amt.quantize(Decimal("0.000001")),
            ytm=ytm.quantize(Decimal("0.00000001")),
            ytw=ytw.quantize(Decimal("0.00000001")) if ytw is not None else None,
            worst_call_date=worst_call_date,
            macaulay_duration=mac_dur.quantize(Decimal("0.000001")),
            modified_duration=mod_dur.quantize(Decimal("0.000001")),
            effective_duration=eff_dur.quantize(Decimal("0.000001")),
            dv01_per_100=dv01_per_100.quantize(Decimal("0.000001")),
            convexity=convexity.quantize(Decimal("0.000001")),
            z_spread_bps=z_spread_bps.quantize(Decimal("0.0001")) if z_spread_bps is not None else None,
            cash_flows=future_flows,
            demand_metrics=demand_metrics,
        )

    @staticmethod
    def _truncate_for_call(
        term: BondTermSheet,
        future_flows: tuple[CashFlow, ...],
        call_date: date,
        call_price_pct: Decimal,
    ) -> tuple[CashFlow, ...]:
        """Build truncated cash-flow stream assuming exercise at call_date."""
        kept: list[CashFlow] = []
        freq_val = term.frequency.value if term.frequency != CouponFrequency.ZERO else 1
        for cf in future_flows:
            if cf.payment_date < call_date:
                kept.append(cf)
            elif cf.payment_date == call_date:
                rem_notional = cf.remaining_notional + cf.principal_amount
                call_principal = rem_notional * (call_price_pct / Decimal("100"))
                kept.append(
                    cf.model_copy(
                        update={
                            "principal_amount": call_principal,
                            "total_amount": cf.coupon_amount + call_principal,
                            "remaining_notional": Decimal("0"),
                        }
                    )
                )
                break
            else:
                # Stub accrual up to call_date
                rem_notional = cf.remaining_notional + cf.principal_amount
                dcf = year_fraction(
                    cf.accrual_start,
                    call_date,
                    term.day_count,
                    ref_start=cf.accrual_start,
                    ref_end=cf.accrual_end,
                    frequency=freq_val,
                )
                stub_coupon = rem_notional * cf.coupon_rate * dcf
                call_principal = rem_notional * (call_price_pct / Decimal("100"))
                kept.append(
                    CashFlow(
                        payment_date=call_date,
                        accrual_start=cf.accrual_start,
                        accrual_end=call_date,
                        coupon_rate=cf.coupon_rate,
                        coupon_amount=stub_coupon,
                        principal_amount=call_principal,
                        total_amount=stub_coupon + call_principal,
                        year_fraction=dcf,
                        remaining_notional=Decimal("0"),
                    )
                )
                break
        return tuple(kept)

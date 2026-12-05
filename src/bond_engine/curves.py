"""Deterministic yield curve interpolation and discount factor engine."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, localcontext

from bond_engine.day_count import year_fraction
from bond_engine.models import DayCountConvention, YieldCurvePoint


class YieldCurve:
    """Piecewise log-linear discount factor curve with spread support."""

    def __init__(
        self,
        points: tuple[YieldCurvePoint, ...],
        spread_bps: Decimal = Decimal("0"),
    ) -> None:
        if not points:
            raise ValueError("YieldCurve requires at least one point")
        self._tenors = [pt.tenor_years for pt in points]
        self._rates = [pt.rate for pt in points]
        self._spread = spread_bps / Decimal("10000")

        with localcontext() as ctx:
            ctx.prec = 28
            self._log_dfs = [
                -(r + self._spread) * t for t, r in zip(self._tenors, self._rates)
            ]

    def shifted(self, bump_bps: Decimal) -> YieldCurve:
        """Return a new YieldCurve with a parallel shift in basis points."""
        pts = tuple(
            YieldCurvePoint(tenor_years=t, rate=r)
            for t, r in zip(self._tenors, self._rates)
        )
        current_bps = self._spread * Decimal("10000")
        return YieldCurve(pts, spread_bps=current_bps + bump_bps)

    def _log_df(self, t: Decimal) -> Decimal:
        if t <= Decimal("0"):
            return Decimal("0")
        if len(self._tenors) == 1:
            return -(self._rates[0] + self._spread) * t
        if t <= self._tenors[0]:
            if self._tenors[0] == Decimal("0"):
                return Decimal("0")
            return -(self._rates[0] + self._spread) * t
        if t >= self._tenors[-1]:
            # Flat forward extrapolation from last zero rate + spread
            return -(self._rates[-1] + self._spread) * t

        # Binary search for bracket [i, i+1]
        lo, hi = 0, len(self._tenors) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if self._tenors[mid] <= t:
                lo = mid
            else:
                hi = mid

        t0, t1 = self._tenors[lo], self._tenors[hi]
        ldf0, ldf1 = self._log_dfs[lo], self._log_dfs[hi]
        w = (t - t0) / (t1 - t0)
        return ldf0 + w * (ldf1 - ldf0)

    def discount_factor(self, t: Decimal) -> Decimal:
        """Compute deterministic discount factor DF(t) = exp(log_df(t))."""
        if t <= Decimal("0"):
            return Decimal("1")
        with localcontext() as ctx:
            ctx.prec = 28
            return self._log_df(t).exp()

    def zero_rate(self, t: Decimal) -> Decimal:
        """Continuously compounded zero rate r(t) = -ln(DF(t)) / t."""
        if t <= Decimal("0"):
            return self._rates[0] + self._spread
        with localcontext() as ctx:
            ctx.prec = 28
            return -self._log_df(t) / t

    def forward_rate(
        self,
        start: date,
        end: date,
        valuation_date: date,
        day_count: DayCountConvention = DayCountConvention.ACT_365F,
    ) -> Decimal:
        """Simple annualized forward rate between start and end dates."""
        if end <= start:
            return Decimal("0")
        t1 = max(Decimal("0"), year_fraction(valuation_date, start, day_count))
        t2 = max(t1, year_fraction(valuation_date, end, day_count))
        tau = year_fraction(start, end, day_count)
        if tau <= Decimal("0"):
            return Decimal("0")
        with localcontext() as ctx:
            ctx.prec = 28
            df1 = self.discount_factor(t1)
            df2 = self.discount_factor(t2)
            return (df1 / df2 - Decimal("1")) / tau

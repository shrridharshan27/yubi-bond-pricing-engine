"""Domain models, term-sheet conventions, and market data schemas."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class DayCountConvention(str, Enum):
    """Standard fixed-income day-count conventions."""

    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    ACT_ACT_ISDA = "ACT/ACT_ISDA"
    ACT_ACT_ICMA = "ACT/ACT_ICMA"
    THIRTY_360_US = "30/360_US"
    THIRTY_E_360 = "30E/360"


class BusinessDayConvention(str, Enum):
    """Business-day roll conventions for coupon and settlement dates."""

    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"


class CouponFrequency(int, Enum):
    """Number of coupon payments per year."""

    ZERO = 0
    ANNUAL = 1
    SEMI_ANNUAL = 2
    QUARTERLY = 4
    MONTHLY = 12


class StubConvention(str, Enum):
    """Coupon schedule stub period placement."""

    NONE = "NONE"
    SHORT_FIRST = "SHORT_FIRST"
    LONG_FIRST = "LONG_FIRST"
    SHORT_LAST = "SHORT_LAST"
    LONG_LAST = "LONG_LAST"


class AmortizationStep(BaseModel):
    """Scheduled principal paydown as a percentage of original face value."""

    model_config = ConfigDict(frozen=True)

    payment_date: date
    principal_pct: Decimal = Field(gt=Decimal("0"), le=Decimal("100"))


class StepUpEntry(BaseModel):
    """Coupon rate step-up/step-down effective on or after effective_date."""

    model_config = ConfigDict(frozen=True)

    effective_date: date
    coupon_rate: Decimal = Field(ge=Decimal("0"), le=Decimal("1"))


class CallScheduleEntry(BaseModel):
    """Issuer call option date and clean call price (% of remaining face)."""

    model_config = ConfigDict(frozen=True)

    call_date: date
    call_price_pct: Decimal = Field(gt=Decimal("0"))


class BondTermSheet(BaseModel):
    """Complete fixed-income instrument specification."""

    model_config = ConfigDict(frozen=True)

    instrument_id: str = Field(min_length=1)
    issue_date: date
    dated_date: date | None = None
    maturity_date: date
    face_value: Decimal = Field(default=Decimal("1000"), gt=Decimal("0"))
    coupon_rate: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("1"))
    frequency: CouponFrequency = CouponFrequency.SEMI_ANNUAL
    day_count: DayCountConvention = DayCountConvention.ACT_ACT_ICMA
    business_day_convention: BusinessDayConvention = BusinessDayConvention.MODIFIED_FOLLOWING
    stub_convention: StubConvention = StubConvention.SHORT_FIRST
    end_of_month: bool = True
    ex_dividend_days: int = Field(default=0, ge=0, le=30)
    settlement_days: int = Field(default=2, ge=0, le=10)
    holidays: tuple[date, ...] = ()
    step_up_schedule: tuple[StepUpEntry, ...] = ()
    amortization_schedule: tuple[AmortizationStep, ...] = ()
    call_schedule: tuple[CallScheduleEntry, ...] = ()
    floating_spread_bps: Decimal | None = None

    @model_validator(mode="after")
    def _validate_dates_and_schedules(self) -> BondTermSheet:
        start = self.dated_date or self.issue_date
        if self.maturity_date <= start:
            raise ValueError("maturity_date must be strictly after dated_date/issue_date")
        if self.frequency == CouponFrequency.ZERO and self.coupon_rate != Decimal("0"):
            raise ValueError("Zero-coupon bond must have coupon_rate == 0")
        if self.amortization_schedule:
            total_pct = sum(s.principal_pct for s in self.amortization_schedule)
            if total_pct != Decimal("100"):
                raise ValueError(
                    f"Amortization schedule principal_pct must sum to 100, got {total_pct}"
                )
        return self


class YieldCurvePoint(BaseModel):
    """Zero-coupon or spot yield curve node (tenor in years, continuously/annually compounded)."""

    model_config = ConfigDict(frozen=True)

    tenor_years: Decimal = Field(ge=Decimal("0"))
    rate: Decimal = Field(gt=Decimal("-0.5"), lt=Decimal("2"))


class DemandCurveModel(BaseModel):
    """Price elasticity of demand model parameters for primary/secondary market clearing."""

    model_config = ConfigDict(frozen=True)

    model_type: Literal["constant_elasticity", "linear", "logistic"] = "constant_elasticity"
    reference_price: Decimal = Field(default=Decimal("100"), gt=Decimal("0"))
    reference_quantity: Decimal = Field(default=Decimal("1000000"), gt=Decimal("0"))
    elasticity: Decimal = Field(default=Decimal("-1.5"), le=Decimal("0"))
    slope: Decimal = Field(default=Decimal("10000"), gt=Decimal("0"))
    max_quantity: Decimal = Field(default=Decimal("2000000"), gt=Decimal("0"))
    steepness: Decimal = Field(default=Decimal("0.25"), gt=Decimal("0"))


class MarketDataSnapshot(BaseModel):
    """Point-in-time market data for deterministic valuation."""

    model_config = ConfigDict(frozen=True)

    valuation_date: date
    settlement_date: date | None = None
    yield_curve: tuple[YieldCurvePoint, ...]
    credit_spread_bps: Decimal = Field(default=Decimal("0"))
    market_clean_price: Decimal | None = Field(default=None, gt=Decimal("0"))
    demand_model: DemandCurveModel | None = None

    @model_validator(mode="after")
    def _validate_curve(self) -> MarketDataSnapshot:
        if not self.yield_curve:
            raise ValueError("yield_curve must contain at least one point")
        tenors = [pt.tenor_years for pt in self.yield_curve]
        if tenors != sorted(tenors) or len(set(tenors)) != len(tenors):
            raise ValueError("yield_curve tenors must be strictly increasing")
        return self


class CashFlow(BaseModel):
    """Single deterministic cash flow event."""

    model_config = ConfigDict(frozen=True)

    payment_date: date
    accrual_start: date
    accrual_end: date
    coupon_rate: Decimal
    coupon_amount: Decimal
    principal_amount: Decimal
    total_amount: Decimal
    year_fraction: Decimal
    remaining_notional: Decimal


class DemandElasticityResult(BaseModel):
    """Demand, price elasticity, and revenue-optimality metrics."""

    model_config = ConfigDict(frozen=True)

    evaluated_price_pct: Decimal
    predicted_quantity: Decimal
    point_price_elasticity: Decimal
    yield_elasticity: Decimal
    gross_proceeds: Decimal
    marginal_revenue: Decimal
    optimal_price_pct: Decimal
    optimal_quantity: Decimal


class PricingResult(BaseModel):
    """Complete deterministic valuation, risk, and elasticity output."""

    model_config = ConfigDict(frozen=True)

    instrument_id: str
    valuation_date: date
    settlement_date: date
    clean_price_pct: Decimal
    dirty_price_pct: Decimal
    accrued_interest_pct: Decimal
    clean_price_amount: Decimal
    dirty_price_amount: Decimal
    accrued_interest_amount: Decimal
    ytm: Decimal
    ytw: Decimal | None
    worst_call_date: date | None
    macaulay_duration: Decimal
    modified_duration: Decimal
    effective_duration: Decimal
    dv01_per_100: Decimal
    convexity: Decimal
    z_spread_bps: Decimal | None
    cash_flows: tuple[CashFlow, ...]
    demand_metrics: DemandElasticityResult | None = None

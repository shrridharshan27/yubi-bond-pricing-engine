"""FastAPI microservice exposing deterministic bond pricing and elasticity endpoints."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict

from bond_engine.batch import BatchBenchmarkStats, price_batch
from bond_engine.models import BondTermSheet, MarketDataSnapshot, PricingResult
from bond_engine.pricer import BondPricer

app = FastAPI(
    title="Yubi High-Precision Bond Pricing Engine",
    version="1.0.0",
    description="Deterministic fixed-income valuation, risk analytics, and price-elasticity API.",
)

_pricer = BondPricer()


class PriceRequest(BaseModel):
    """Single instrument pricing request."""

    model_config = ConfigDict(frozen=True)

    term_sheet: BondTermSheet
    market_data: MarketDataSnapshot


class BatchPriceRequest(BaseModel):
    """Batch pricing request."""

    model_config = ConfigDict(frozen=True)

    items: list[PriceRequest]
    workers: int = 1


class BatchPriceResponse(BaseModel):
    """Batch pricing response with throughput telemetry."""

    model_config = ConfigDict(frozen=True)

    results: list[PricingResult]
    stats: BatchBenchmarkStats


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness and readiness check."""
    return {"status": "ok", "engine": "yubi-bond-pricing-engine", "precision": "Decimal(28)"}


@app.post("/v1/price", response_model=PricingResult)
def price_bond(req: PriceRequest) -> PricingResult:
    """Price a single bond deterministically."""
    try:
        return _pricer.price(req.term_sheet, req.market_data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/v1/price/batch", response_model=BatchPriceResponse)
def price_bond_batch(req: BatchPriceRequest) -> BatchPriceResponse:
    """Price a batch of bonds deterministically with latency/throughput stats."""
    try:
        pairs = [(item.term_sheet, item.market_data) for item in req.items]
        results, stats = price_batch(pairs, workers=req.workers)
        return BatchPriceResponse(results=results, stats=stats)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

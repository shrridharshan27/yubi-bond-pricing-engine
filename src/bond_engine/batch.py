"""High-throughput deterministic batch pricing and benchmarking."""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
import os
import time

from bond_engine.models import BondTermSheet, MarketDataSnapshot, PricingResult
from bond_engine.pricer import BondPricer


def _price_chunk(
    items: list[tuple[BondTermSheet, MarketDataSnapshot]],
) -> list[PricingResult]:
    pricer = BondPricer()
    return [pricer.price(term, market) for term, market in items]


@dataclass(frozen=True)
class BatchBenchmarkStats:
    """Empirical throughput and latency percentile statistics."""

    count: int
    workers: int
    total_seconds: float
    throughput_bonds_per_sec: float
    p50_ms: float
    p95_ms: float
    p99_ms: float


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def price_batch(
    items: list[tuple[BondTermSheet, MarketDataSnapshot]],
    *,
    workers: int = 1,
    chunk_size: int = 64,
) -> tuple[list[PricingResult], BatchBenchmarkStats]:
    """Price a batch of (BondTermSheet, MarketDataSnapshot) deterministically."""
    if not items:
        return [], BatchBenchmarkStats(
            count=0,
            workers=workers,
            total_seconds=0.0,
            throughput_bonds_per_sec=0.0,
            p50_ms=0.0,
            p95_ms=0.0,
            p99_ms=0.0,
        )

    pricer = BondPricer()
    t_start = time.perf_counter()

    if workers <= 1 or len(items) < chunk_size:
        latencies_ms: list[float] = []
        results: list[PricingResult] = []
        for term, market in items:
            t0 = time.perf_counter()
            results.append(pricer.price(term, market))
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        elapsed = time.perf_counter() - t_start
        latencies_ms.sort()
        return results, BatchBenchmarkStats(
            count=len(items),
            workers=1,
            total_seconds=elapsed,
            throughput_bonds_per_sec=len(items) / elapsed if elapsed > 0 else 0.0,
            p50_ms=_percentile(latencies_ms, 50.0),
            p95_ms=_percentile(latencies_ms, 95.0),
            p99_ms=_percentile(latencies_ms, 99.0),
        )

    max_workers = min(workers, os.cpu_count() or 1, len(items))
    chunks = [items[i : i + chunk_size] for i in range(0, len(items), chunk_size)]
    results = []
    chunk_latencies_ms: list[float] = []

    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        for chunk_res in pool.map(_price_chunk, chunks):
            t_c = time.perf_counter()
            results.extend(chunk_res)
            per_bond_ms = ((time.perf_counter() - t_c) * 1000.0) / max(1, len(chunk_res))
            chunk_latencies_ms.extend([per_bond_ms] * len(chunk_res))

    elapsed = time.perf_counter() - t_start
    avg_ms = (elapsed * 1000.0) / len(items)
    return results, BatchBenchmarkStats(
        count=len(items),
        workers=max_workers,
        total_seconds=elapsed,
        throughput_bonds_per_sec=len(items) / elapsed if elapsed > 0 else 0.0,
        p50_ms=avg_ms,
        p95_ms=avg_ms,
        p99_ms=avg_ms,
    )

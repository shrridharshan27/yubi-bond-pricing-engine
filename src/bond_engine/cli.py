"""CLI entrypoint for end-to-end deterministic bond pricing and benchmarking."""

from __future__ import annotations

import argparse
from decimal import Decimal
import json
from pathlib import Path

from pydantic import BaseModel
from rich.console import Console
from rich.table import Table

from bond_engine.batch import price_batch
from bond_engine.models import BondTermSheet, MarketDataSnapshot, PricingResult
from bond_engine.pricer import BondPricer


class PortfolioEntry(BaseModel):
    term_sheet: BondTermSheet
    market_data: MarketDataSnapshot


class SamplePortfolio(BaseModel):
    instruments: list[PortfolioEntry]


def _verify_invariants(results: list[PricingResult]) -> None:
    for res in results:
        diff = abs((res.clean_price_amount + res.accrued_interest_amount) - res.dirty_price_amount)
        if diff > Decimal("0.000005"):
            raise AssertionError(
                f"Accounting identity violated for {res.instrument_id}: clean+accrued != dirty (diff={diff})"
            )
        if res.demand_metrics is not None and res.demand_metrics.point_price_elasticity > Decimal("0"):
            raise AssertionError(
                f"Positive price elasticity violated for {res.instrument_id}"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Yubi High-Precision Bond Pricing Engine CLI")
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data/sample_portfolio.json"),
        help="Path to input JSON portfolio",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output/pricing_report.json"),
        help="Path to output JSON report",
    )
    parser.add_argument(
        "--benchmark",
        action="store_true",
        help="Run throughput & determinism benchmark",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Number of instruments for throughput benchmark",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Worker processes for parallel batch benchmark",
    )
    args = parser.parse_args(argv)

    console = Console()
    raw = json.loads(args.input.read_text(encoding="utf-8"))
    portfolio = SamplePortfolio.model_validate(raw)

    pricer = BondPricer()
    results = [pricer.price(item.term_sheet, item.market_data) for item in portfolio.instruments]
    _verify_invariants(results)

    table = Table(title="Yubi High-Precision Bond Pricing Engine — Portfolio Valuation")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Clean %", justify="right")
    table.add_column("Accrued %", justify="right")
    table.add_column("Dirty %", justify="right")
    table.add_column("YTM %", justify="right")
    table.add_column("YTW %", justify="right")
    table.add_column("ModDur", justify="right")
    table.add_column("DV01", justify="right")
    table.add_column("Z-Spd(bps)", justify="right")
    table.add_column("Elast(Ed)", justify="right")
    table.add_column("Opt Px%", justify="right")

    for r in results:
        ed_str = f"{r.demand_metrics.point_price_elasticity:.3f}" if r.demand_metrics else "-"
        opt_str = f"{r.demand_metrics.optimal_price_pct:.2f}" if r.demand_metrics else "-"
        ytw_str = f"{r.ytw * 100:.4f}" if r.ytw is not None else "-"
        z_str = f"{r.z_spread_bps:.2f}" if r.z_spread_bps is not None else "-"
        table.add_row(
            r.instrument_id,
            f"{r.clean_price_pct:.4f}",
            f"{r.accrued_interest_pct:.4f}",
            f"{r.dirty_price_pct:.4f}",
            f"{r.ytm * 100:.4f}",
            ytw_str,
            f"{r.modified_duration:.4f}",
            f"{r.dv01_per_100:.5f}",
            z_str,
            ed_str,
            opt_str,
        )

    console.print(table)
    console.print(f"[green]Invariants verified across {len(results)} instruments (Clean + Accrued == Dirty, Ed <= 0).[/green]")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    payload = [r.model_dump(mode="json") for r in results]
    args.output.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    console.print(f"Saved detailed report to [bold]{args.output}[/bold]")

    if args.benchmark:
        pairs = [(item.term_sheet, item.market_data) for item in portfolio.instruments]
        bench_items = [pairs[i % len(pairs)] for i in range(args.batch_size)]

        res_single, stats_single = price_batch(bench_items, workers=1)
        res_par, stats_par = price_batch(bench_items, workers=args.workers)

        if res_single != res_par:
            raise AssertionError("Determinism violation: parallel batch output differs from single-threaded output")

        bench_table = Table(title=f"Deterministic Batch Benchmark ({args.batch_size} Instruments)")
        bench_table.add_column("Mode")
        bench_table.add_column("Workers", justify="right")
        bench_table.add_column("Elapsed (s)", justify="right")
        bench_table.add_column("Throughput (bonds/s)", justify="right")
        bench_table.add_column("p50 (ms)", justify="right")
        bench_table.add_column("p95 (ms)", justify="right")
        bench_table.add_column("p99 (ms)", justify="right")

        for label, st in [("Single-Thread", stats_single), ("Multi-Process", stats_par)]:
            bench_table.add_row(
                label,
                str(st.workers),
                f"{st.total_seconds:.4f}",
                f"{st.throughput_bonds_per_sec:.1f}",
                f"{st.p50_ms:.3f}",
                f"{st.p95_ms:.3f}",
                f"{st.p99_ms:.3f}",
            )
        console.print(bench_table)
        console.print("[green]Bit-for-bit Decimal parity verified between single-threaded and parallel batch execution.[/green]")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

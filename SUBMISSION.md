**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine  
**Candidate Name:** Shrri Dharshan DR  
**Institution & Roll Identifier:** VIT Chennai | 23BPS1090 (Neo ID: V3K5M8Y3)  
**GitHub Repository Link:** https://github.com/shrridharshan27/yubi-bond-pricing-engine  
**Target Commit Hash:** `ba3c2e286f276c7bd4c5e5f9b61c9b3e5690c985` (base implementation)  

## 1. Problem Definition
Institutional fixed-income platforms require deterministic, audit-grade bond valuation across heterogeneous term sheets (bullet, zero-coupon, amortizing, step-up, callable, and floating-rate notes), calendar/day-count conventions, and market data snapshots. Standard IEEE-754 `float` arithmetic introduces binary rounding drift in accrued interest and cash flows, while naive root-finders can diverge on distressed or negative-yield bonds. Furthermore, primary issuance and secondary quoting require coupling valuation with price elasticity of demand to determine revenue-optimal offer prices.

## 2. Solution Approach with Use Case
**User Workflow:**
1. Supply a JSON portfolio of `BondTermSheet` and `MarketDataSnapshot` objects (or POST to `/v1/price`).
2. `calendars.py` and `schedule.py` generate business-day-adjusted cash flows with EOM preservation and stub handling.
3. `curves.py` builds a piecewise log-linear discount curve and projects forward rates for FRNs.
4. `pricer.py` computes accrued interest, clean/dirty NPV, YTM, Yield-to-Worst (YTW), Macaulay/Modified/Effective Duration, DV01, Convexity, and Z-spread.
5. `elasticity.py` evaluates institutional demand curves ($Q(P)$, $E_d$, $E_y$) and solves for revenue-maximizing offer prices.
6. `cli.py` verifies accounting invariants and emits `output/pricing_report.json`.

**Decision Trade-off:** Chose Python `decimal.Decimal(prec=28)` over IEEE-754 `float64` / NumPy for core pricing. This trades raw C-speed vectorization for zero binary-representation drift and bit-for-bit reproducibility across single-thread and multi-process execution.

## 3. User Interface Design
- **CLI (`bond_engine.cli`):** Rich terminal tables displaying Clean/Dirty %, Accrued %, YTM, YTW, ModDur, DV01, Z-spread, Price Elasticity ($E_d$), and Optimal Price %, plus inline invariant verification and batch benchmark telemetry.
- **REST API (`bond_engine.api`):** FastAPI service exposing `/health`, `/v1/price`, and `/v1/price/batch` with interactive OpenAPI/Swagger UI at `/docs`.

## 4. System Architecture & Technical Approach
- **Data Structures:** Immutable frozen Pydantic v2 models (`BondTermSheet`, `MarketDataSnapshot`, `CashFlow`, `PricingResult`) prevent cross-worker state mutation.
- **Day-Count & Schedules:** Exact `Decimal` implementations of `ACT/360`, `ACT/365F`, `30/360_US`, `30E/360`, `ACT/ACT_ISDA` (year-boundary leap splitting), and `ACT/ACT_ICMA` (reference period stub rule).
- **Curve & Solvers:** Piecewise log-linear discount factor interpolation ($\ln DF(t)$) guarantees positive forward rates. YTM uses safeguarded Newton-Raphson with bisection fallback ($|f(y)| \le 10^{-12} \cdot \text{face}$); Z-spread uses 80-step bisection on $[-5000, +10000]$ bps.
- **Price Elasticity:** Supports constant-elasticity ($Q_0(P/P_0)^\varepsilon$), linear ($Q_0 - b(P-P_0)$), and logistic curves. Yield elasticity uses the chain rule $E_y = E_d \cdot (-D_{\text{mod}} \cdot y)$; optimal price solves $E_d(P^*) = -1$.

## 5. Invariants, Concurrency & Edge Conditions
**Guaranteed Invariants:**
- **Accounting Identity:** $|\text{Clean} + \text{Accrued} - \text{Dirty}| \le 3 \times 10^{-6}$.
- **Monotonicity & Convexity:** $+50$ bps spread shock strictly reduces dirty price and raises YTM; option-free convexity $> 0$; $D_{\text{mac}} \ge D_{\text{mod}}$ for $y > 0$.
- **Elasticity Bounds:** $E_d \le 0$ and $E_y \ge 0$ for $y > 0$.
- **Parallel Determinism:** `price_batch(..., workers=4)` matches single-threaded `price_batch(..., workers=1)` bit-for-bit.

**Edge Cases Tested:** Leap-year ISDA splits, Feb 28/29 EOM rolls, ex-dividend negative accrued interest, negative yields ($-0.5\%$), short/long stubs, amortizing notional decay, and callable YTW.

## 6. Empirical Benchmarks & Performance Metrics
Measured on Windows 11 (Python 3.13/3.14, 1,000 heterogeneous instruments including full YTM, Z-spread bisection, ±1 bp effective duration, and elasticity):
- **Single-Thread (1 worker):** `47.3618 s` | `21.1 bonds/s` | `p50: 38.322 ms` | `p95: 104.271 ms` | `p99: 129.652 ms`.
- **Multi-Process (4 workers):** `17.4486 s` | `57.3 bonds/s` (**2.71× speedup**) | `17.449 ms/bond` avg.
- **Test Suite:** `26/26` pytest unit, edge-case, and randomized invariant tests passing.

## 7. Trade-Off Analysis & Scalability Limits
- **Trade-off:** Using `Decimal(28)` inside `ProcessPoolExecutor` prioritizes financial exactness over SIMD throughput; Z-spread bisection (80 curve evaluations/bond) dominates CPU time.
- **10× Bottleneck & Remediation:** At 10,000+ bonds/sec, Python `Decimal` object allocation and pickle IPC overhead become bottlenecks. **Remediation:** Pre-bracket Z-spread via analytical duration approximation ($s_0 \approx \Delta P / (P \cdot D_{\text{mod}})$) to cut solver iterations by ~10×, and offload inner PV loops to a Rust/PyO3 fixed-point (`i128`) extension.

## 8. AI Assistance Audit Log (Mandatory)
- **Tools Used:** Antigravity (Gemini 4 Hydrogen Medium) for scaffolding, financial math implementation, and test generation.
- **Diagnosed AI Flaw & Fix:** During initial test generation, the AI wrote `test_bullet_semi_annual_eom_preservation` expecting `30/360_US` to yield exact `0.5` year fractions across `2025-08-31 → 2026-02-28` (`30.00` coupon). Execution failed because under ISDA 2006 `30/360_US`, `d2` on Feb 28 only rolls to 30 when `d1` is also in February—yielding `178/360`, not `180/360`. Verified `day_count.py` matched ISDA rules and fixed the test to use `ACT/ACT_ICMA` for EOM semi-annual `0.5` coupon parity.

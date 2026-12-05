# Yubi High-Precision Bond Pricing Engine

A deterministic, high-throughput fixed-income pricing, risk analytics, and price-elasticity engine built in Python 3.14 with `decimal.Decimal(28)` monetary precision.

## Architecture & Execution Flow

```
BondTermSheet + MarketDataSnapshot (Pydantic v2, frozen)
   │
   ├─► calendars.py   ──► Business-day roll & EOM schedule dates
   ├─► day_count.py   ──► Exact Decimal DCF (ACT/360, ACT/365F, 30/360_US, 30E/360, ACT/ACT ISDA & ICMA)
   ├─► schedule.py    ──► Contractual CashFlows (bullet, zero, step-up, amortizing, FRN, stubs)
   ├─► curves.py      ──► Log-linear discount factor curve & forward projection
   ├─► pricer.py      ──► Accrued interest, Clean/Dirty NPV, YTM/YTW (Newton+Bisection), Duration, DV01, Z-spread
   ├─► elasticity.py  ──► Point price elasticity, yield elasticity (chain rule), revenue-optimal offer price
   └─► batch.py       ──► Deterministic chunked single-thread & multi-process execution
```

## Repository Structure

```
yubi/
├── README.md                 # Architectural execution flow & run commands
├── SUBMISSION.md             # Technical engineering write-up (<= 800 words)
├── Dockerfile                # Reproducible container definition
├── Makefile                  # One-command build, test, and execution targets
├── pyproject.toml            # Strictly pinned dependencies
├── data/
│   └── sample_portfolio.json # Heterogeneous sample fixed-income portfolio
├── src/bond_engine/          # Modular core pricing, risk, elasticity, CLI & API
└── tests/                    # Unit, edge-case, and invariant verification suite
```

## One-Command Execution

Run end-to-end valuation, invariant verification, and throughput benchmarking on the sample portfolio:

```bash
python -m bond_engine.cli --input data/sample_portfolio.json --benchmark
```

Or via `make`:

```bash
make run
```

Or via Docker:

```bash
docker build -t yubi-bond-engine:latest . && docker run --rm yubi-bond-engine:latest
```

## Running Tests & API Server

```bash
# Run full unit, edge-case, and invariant test suite
pytest

# Start FastAPI microservice (Swagger UI at http://localhost:8000/docs)
uvicorn bond_engine.api:app --host 0.0.0.0 --port 8000
```

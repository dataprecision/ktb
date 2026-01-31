# KTB — Ketav Trading Bot

Regime-aware, multi-strategy crypto trading bot for Binance.

## Architecture

- **Regime Detection**: Classifies market as RANGING / TRENDING_UP / TRENDING_DOWN / HIGH_VOLATILITY
- **Grid Strategy**: Spot grid on BTC/USDT for ranging markets (73% allocation)
- **Momentum Strategy**: Perpetual futures on SOL/USDT for trending markets (13% allocation)
- **Funding Arb**: Delta-neutral funding rate collection on BTC (7% allocation)

## Quick Start

```bash
cd backend
python -m venv .venv --prompt ktb
source .venv/bin/activate
pip install -e ".[dev]"
cp ../.env.example .env  # edit with your values
ktb check               # verify environment
```

## Project Structure

```
KTB/
├── docs/               # Strategy and tech docs
├── backend/            # Python backend (FastAPI + trading engine)
│   ├── src/ktb/        # Source code
│   ├── tests/          # Test suite
│   └── alembic/        # Database migrations
└── frontend/           # Next.js dashboard (Phase 7)
```

## CLI Commands

```bash
ktb version             # Print version
ktb check               # Verify environment (DB, Redis, imports)
ktb fetch-data          # Fetch historical OHLCV data (Phase 2)
ktb run-backtest        # Run backtesting engine (Phase 5)
```

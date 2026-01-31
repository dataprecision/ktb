# KTB Tech Stack

## Core Runtime

| Component | Technology | Version | Rationale |
|-----------|-----------|---------|-----------|
| Language | Python | 3.11 | asyncio maturity, ccxt/TA-Lib ecosystem, type hints |
| Package Manager | pip + pyproject.toml | PEP 621 | Standard, hatch build backend |
| Virtual Env | venv | stdlib | No extra tooling needed |

## Trading & Data

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Exchange Library | ccxt >=4.4 | Unified API for 100+ exchanges, async support, well-maintained |
| Technical Analysis | TA-Lib >=0.4.28 | C-backed performance, industry-standard indicators, numpy interop |
| Numerical | numpy >=1.26 | Array operations for indicator computation, zero-copy with TA-Lib |

## Backend

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Web Framework | FastAPI >=0.104 | Async-native, auto OpenAPI docs, Pydantic integration |
| ASGI Server | Uvicorn + uvloop | High-performance async event loop |
| Settings | pydantic-settings >=2.1 | Type-safe config from env vars, .env file support |
| CLI | Typer >=0.9 | Type-hint driven CLI, built on Click |
| HTTP Client | httpx >=0.25 | Async HTTP for external API calls |
| Logging | structlog >=23.2 | Structured JSON logging, async-compatible |

## Data Layer

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Database | PostgreSQL 14 | JSONB for flexible storage, robust indexing, production-grade |
| ORM | SQLAlchemy >=2.0 (async) | Async session support, mature migrations via Alembic |
| Driver | asyncpg >=0.29 | Fastest async PostgreSQL driver for Python |
| Migrations | Alembic >=1.13 | Standard SQLAlchemy migration tool, async support |
| Cache/Pub-Sub | Redis >=5.0 (hiredis) | Backtest progress tracking, future WebSocket pub/sub |

## Frontend (Phase 7)

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Framework | Next.js (App Router) | SSR/SSG, file-based routing, React Server Components |
| Language | TypeScript | Type safety, better DX |
| Styling | Tailwind CSS | Utility-first, rapid UI development |
| Components | shadcn/ui | Accessible, composable, not a dependency |
| Charts | Lightweight Charts (TradingView) | Purpose-built financial charts, WebGL rendering |
| Data Fetching | TanStack Query | Cache management, background refetch, optimistic updates |
| Tables | TanStack Table | Headless, sortable, filterable, virtualizable |
| Other Charts | Recharts | Equity curves, drawdown area charts |

## Testing

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Test Runner | pytest >=7.4 | Standard Python testing, rich plugin ecosystem |
| Async Tests | pytest-asyncio >=0.23 | Native async test support |
| Coverage | pytest-cov >=4.1 | Coverage reporting |
| Linting | Ruff >=0.1 | Fast Python linter and formatter (replaces flake8+isort+black) |
| Type Checking | mypy >=1.7 | Static type analysis with Pydantic plugin |

## Deployment (Phase 9)

| Component | Technology | Rationale |
|-----------|-----------|-----------|
| Containers | Docker + docker-compose | Reproducible environments |
| VPS | Hetzner Singapore | Low-latency to Binance Asia servers, ~$5.40/mo |
| Reverse Proxy | Nginx | SSL termination, static file serving |
| CI/CD | GitHub Actions | Free for public repos, integrated with GitHub |

## Architecture Decisions

### Why PostgreSQL over SQLite
- Concurrent async access from FastAPI + trading engine
- JSONB columns for flexible backtest config/results storage
- Proper indexing for time-series candle queries
- Production-ready from day one — no migration later

### Why ccxt over python-binance
- Exchange-agnostic: can switch to Bybit/OKX with minimal code changes
- Unified API across spot and futures
- Active maintenance with 30K+ GitHub stars
- Async WebSocket support via ccxt.pro

### Why TA-Lib (C) over pure-Python alternatives
- 10-100x faster than pandas-ta for full indicator computation
- Battle-tested in institutional trading systems
- Causal (backward-looking) by design — safe for backtesting without lookahead
- Computes entire array in one call — O(n) for backtest engine

### Why FastAPI over Django/Flask
- Native async/await — matches our async trading engine
- Auto-generated OpenAPI docs for frontend integration
- Pydantic integration for request/response validation
- BackgroundTask support for long-running backtests

### Why Lightweight Charts over D3/Plotly
- Purpose-built for financial OHLCV data
- WebGL rendering handles 10K+ candles smoothly
- Built-in crosshair, tooltips, time axis formatting
- Trade marker overlays via Series Markers API

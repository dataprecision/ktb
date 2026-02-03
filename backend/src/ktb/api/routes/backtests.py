"""Backtest API routes."""

import json
from datetime import datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ktb.api.deps import get_db
from ktb.models.backtest import BacktestRun, BacktestTrade

router = APIRouter(prefix="/backtests", tags=["backtests"])


# --- Request/Response Models ---


class BacktestRequest(BaseModel):
    start_date: str  # YYYY-MM-DD
    end_date: str
    initial_capital: float = 3000.0
    grid_capital: float | None = None
    momentum_capital: float | None = None
    arb_capital: float | None = None
    version: str = "v2"


class MetricsResponse(BaseModel):
    total_return_pct: float
    annualized_return_pct: float
    sharpe_ratio: float
    sortino_ratio: float
    max_drawdown_pct: float
    max_drawdown_duration_bars: int
    win_rate: float
    profit_factor: float
    calmar_ratio: float
    total_trades: int
    total_fees: float
    final_equity: float


class BacktestSummary(BaseModel):
    id: int
    start_date: str
    end_date: str
    status: str
    initial_capital: float
    final_equity: float
    total_return_pct: float
    sharpe_ratio: float
    total_trades: int
    created_at: str
    version_name: str | None = None


class BacktestDetail(BacktestSummary):
    metrics: MetricsResponse
    config: dict


class TradeResponse(BaseModel):
    id: int
    timestamp: str
    symbol: str
    side: str
    amount: float
    price: float
    fee: float
    pnl: float
    strategy: str


class EquityCurveResponse(BaseModel):
    equity: list[float]
    timestamps: list[str] | None = None


class RegimeHistoryResponse(BaseModel):
    regimes: list[str]


# --- Background Task ---


async def run_backtest_task(run_id: int, request: BacktestRequest):
    """Execute backtest in background and update the DB record."""
    from ktb.backtesting.engine import BacktestConfig, BacktestEngine
    from ktb.config.versions import load_version
    from ktb.data.candle_store import CandleStore
    from ktb.data.schemas import Timeframe
    from ktb.models.base import async_session_factory

    async with async_session_factory() as session:
        try:
            start = datetime.fromisoformat(request.start_date)
            end = datetime.fromisoformat(request.end_date)
            warmup = start - timedelta(days=40)

            # Load strategy version
            strat_version = load_version(request.version)

            store = CandleStore(session)
            candles = await store.get_candles("BTC/USDT", Timeframe.H4, warmup, end)
            funding_raw = await store.get_funding_rates("BTC/USDT", warmup, end)
            funding = [(f.timestamp, f.funding_rate) for f in funding_raw] or None

            config = BacktestConfig(
                initial_capital=request.initial_capital,
                grid_capital=request.grid_capital or strat_version.capital.grid,
                momentum_capital=request.momentum_capital or strat_version.capital.momentum,
                arb_capital=request.arb_capital or strat_version.capital.arb,
                version=strat_version,
            )
            engine = BacktestEngine(config)
            result = engine.run(candles, funding_rates=funding)

            # Update the run record
            run = await session.get(BacktestRun, run_id)
            if run:
                m = result.metrics
                run.status = "completed"
                run.start_date = result.timestamps[0]
                run.end_date = result.timestamps[-1]
                run.final_equity = m.final_equity
                run.total_return_pct = m.total_return_pct
                run.annualized_return_pct = m.annualized_return_pct
                run.sharpe_ratio = m.sharpe_ratio
                run.sortino_ratio = m.sortino_ratio
                run.max_drawdown_pct = m.max_drawdown_pct
                run.max_drawdown_duration_bars = m.max_drawdown_duration_bars
                run.win_rate = m.win_rate
                run.profit_factor = m.profit_factor
                run.calmar_ratio = m.calmar_ratio
                run.total_trades = m.total_trades
                run.total_fees = m.total_fees
                run.equity_curve_json = json.dumps(result.equity_curve)
                run.regime_history_json = json.dumps(result.regimes)
                run.config_json = json.dumps({
                    "initial_capital": config.initial_capital,
                    "grid_capital": config.grid_capital,
                    "momentum_capital": config.momentum_capital,
                    "arb_capital": config.arb_capital,
                    "version": strat_version.to_dict(),
                })

                for trade in result.trades:
                    bt = BacktestTrade(
                        run_id=run_id,
                        timestamp=datetime.fromisoformat(trade["timestamp"]),
                        symbol=trade["symbol"],
                        side=trade["side"],
                        amount=trade["amount"],
                        price=trade["price"],
                        fee=trade["fee"],
                        pnl=trade["pnl"],
                        strategy=trade["strategy"],
                    )
                    session.add(bt)

                await session.commit()
        except Exception:
            async with async_session_factory() as err_session:
                run = await err_session.get(BacktestRun, run_id)
                if run:
                    run.status = "failed"
                    await err_session.commit()


# --- Routes ---


@router.post("", response_model=BacktestSummary, status_code=201)
async def create_backtest(
    request: BacktestRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """Start a new backtest run (executes in background)."""
    from ktb.config.versions import load_version

    strat_version = load_version(request.version)

    config_dict = {
        "initial_capital": request.initial_capital,
        "grid_capital": request.grid_capital or strat_version.capital.grid,
        "momentum_capital": request.momentum_capital or strat_version.capital.momentum,
        "arb_capital": request.arb_capital or strat_version.capital.arb,
        "version": strat_version.to_dict(),
    }

    run = BacktestRun(
        start_date=datetime.fromisoformat(request.start_date),
        end_date=datetime.fromisoformat(request.end_date),
        status="running",
        version_name=request.version,
        config_json=json.dumps(config_dict),
        initial_capital=request.initial_capital,
        final_equity=0,
        total_return_pct=0,
        annualized_return_pct=0,
        sharpe_ratio=0,
        sortino_ratio=0,
        max_drawdown_pct=0,
        max_drawdown_duration_bars=0,
        win_rate=0,
        profit_factor=0,
        calmar_ratio=0,
        total_trades=0,
        total_fees=0,
        equity_curve_json="[]",
        regime_history_json="[]",
    )
    db.add(run)
    await db.flush()

    background_tasks.add_task(run_backtest_task, run.id, request)

    return BacktestSummary(
        id=run.id,
        start_date=request.start_date,
        end_date=request.end_date,
        status="running",
        initial_capital=request.initial_capital,
        final_equity=0,
        total_return_pct=0,
        sharpe_ratio=0,
        total_trades=0,
        created_at=datetime.now().isoformat(),
        version_name=request.version,
    )


@router.get("", response_model=list[BacktestSummary])
async def list_backtests(db: AsyncSession = Depends(get_db)):
    """List all backtest runs."""
    result = await db.execute(
        select(BacktestRun).order_by(BacktestRun.id.desc())
    )
    runs = result.scalars().all()
    return [
        BacktestSummary(
            id=r.id,
            start_date=r.start_date.isoformat(),
            end_date=r.end_date.isoformat(),
            status=r.status,
            initial_capital=r.initial_capital,
            final_equity=r.final_equity,
            total_return_pct=r.total_return_pct,
            sharpe_ratio=r.sharpe_ratio,
            total_trades=r.total_trades,
            created_at=r.created_at.isoformat() if r.created_at else "",
            version_name=r.version_name,
        )
        for r in runs
    ]


@router.get("/{run_id}", response_model=BacktestDetail)
async def get_backtest(run_id: int, db: AsyncSession = Depends(get_db)):
    """Get full backtest results."""
    run = await db.get(BacktestRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Backtest not found")

    return BacktestDetail(
        id=run.id,
        start_date=run.start_date.isoformat(),
        end_date=run.end_date.isoformat(),
        status=run.status,
        initial_capital=run.initial_capital,
        final_equity=run.final_equity,
        total_return_pct=run.total_return_pct,
        sharpe_ratio=run.sharpe_ratio,
        total_trades=run.total_trades,
        created_at=run.created_at.isoformat() if run.created_at else "",
        version_name=run.version_name,
        metrics=MetricsResponse(
            total_return_pct=run.total_return_pct,
            annualized_return_pct=run.annualized_return_pct,
            sharpe_ratio=run.sharpe_ratio,
            sortino_ratio=run.sortino_ratio,
            max_drawdown_pct=run.max_drawdown_pct,
            max_drawdown_duration_bars=run.max_drawdown_duration_bars,
            win_rate=run.win_rate,
            profit_factor=run.profit_factor,
            calmar_ratio=run.calmar_ratio,
            total_trades=run.total_trades,
            total_fees=run.total_fees,
            final_equity=run.final_equity,
        ),
        config=json.loads(run.config_json),
    )


@router.get("/{run_id}/trades", response_model=list[TradeResponse])
async def get_backtest_trades(
    run_id: int,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: AsyncSession = Depends(get_db),
):
    """Get trades for a backtest run (paginated)."""
    run = await db.get(BacktestRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Backtest not found")

    result = await db.execute(
        select(BacktestTrade)
        .where(BacktestTrade.run_id == run_id)
        .order_by(BacktestTrade.timestamp)
        .offset(offset)
        .limit(limit)
    )
    trades = result.scalars().all()
    return [
        TradeResponse(
            id=t.id,
            timestamp=t.timestamp.isoformat(),
            symbol=t.symbol,
            side=t.side,
            amount=t.amount,
            price=t.price,
            fee=t.fee,
            pnl=t.pnl,
            strategy=t.strategy,
        )
        for t in trades
    ]


@router.get("/{run_id}/equity", response_model=EquityCurveResponse)
async def get_equity_curve(run_id: int, db: AsyncSession = Depends(get_db)):
    """Get equity curve data."""
    run = await db.get(BacktestRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Backtest not found")

    return EquityCurveResponse(equity=json.loads(run.equity_curve_json))


@router.get("/{run_id}/regimes", response_model=RegimeHistoryResponse)
async def get_regime_history(run_id: int, db: AsyncSession = Depends(get_db)):
    """Get regime history."""
    run = await db.get(BacktestRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Backtest not found")

    return RegimeHistoryResponse(regimes=json.loads(run.regime_history_json))


@router.delete("/{run_id}", status_code=204)
async def delete_backtest(run_id: int, db: AsyncSession = Depends(get_db)):
    """Delete a backtest run."""
    run = await db.get(BacktestRun, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Backtest not found")

    await db.delete(run)

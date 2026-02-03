"""Grid-only backtest engine for parameter sweep.

Stripped-down loop: no regime detection, no momentum, no funding arb, no risk manager.
Grid is always active. Returns metrics only (no equity curve storage to save memory
across 2,400 runs).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np

from ktb.backtesting.metrics import BacktestMetrics, compute_metrics
from ktb.backtesting.simulated_exchange import SimulatedExchange
from ktb.exchange.interface import OrderSide
from ktb.indicators.engine import IndicatorResult
from ktb.strategies.grid import GridStrategy


@dataclass
class GridSweepParams:
    """Parameters for a single grid sweep run."""

    grid_range_pct: float
    num_levels: int
    stop_loss_pct: float
    atr_range_mult: float = 6.0
    recalibrate_hours: int = 24
    recalibrate_shift_pct: float = 0.08
    min_range_pct: float = 0.04
    max_range_pct: float = 0.12


@dataclass
class GridBacktestResult:
    """Lightweight result — metrics only, no equity curve."""

    params: GridSweepParams
    metrics: BacktestMetrics
    start_idx: int
    end_idx: int


def run_grid_backtest(
    symbol: str,
    timestamps: np.ndarray,
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    volumes: np.ndarray,
    indicators: IndicatorResult,
    start_idx: int,
    end_idx: int,
    params: GridSweepParams,
    capital: float = 1200.0,
) -> GridBacktestResult:
    """Run grid-only backtest on a slice of pre-computed data.

    Args:
        symbol: Trading pair (e.g. "BTC/USDT")
        timestamps: Full array of timestamps (datetime objects)
        opens/highs/lows/closes/volumes: Full OHLCV numpy arrays
        indicators: Pre-computed IndicatorResult on the full array
        start_idx: Start index in the arrays (inclusive)
        end_idx: End index in the arrays (exclusive)
        params: Grid strategy parameters to test
        capital: Starting capital for this run

    Returns:
        GridBacktestResult with metrics
    """
    exchange = SimulatedExchange(capital)
    grid = GridStrategy(
        symbol=symbol,
        capital=capital,
        grid_range_pct=params.grid_range_pct,
        num_levels=params.num_levels,
        recalibrate_hours=params.recalibrate_hours,
        recalibrate_shift_pct=params.recalibrate_shift_pct,
        stop_loss_pct=params.stop_loss_pct,
        min_range_pct=params.min_range_pct,
        max_range_pct=params.max_range_pct,
        atr_range_mult=params.atr_range_mult,
    )
    grid.activate()

    equity_curve: list[float] = []
    trade_pnls: list[float] = []

    for i in range(start_idx, end_idx):
        ts = timestamps[i]
        if isinstance(ts, np.datetime64):
            ts = ts.astype("datetime64[ms]").astype(datetime)
        o, h, l, c, v = opens[i], highs[i], lows[i], closes[i], volumes[i]

        # 1. Process candle through exchange (fills pending orders)
        fills = exchange.process_candle(symbol, ts, o, h, l, c)

        # 2. Notify grid of fills → reactive orders
        for fill in fills:
            reactive_orders = grid.on_fill(fill)
            for order in reactive_orders:
                exchange.place_order(order)
            if fill.pnl != 0:
                trade_pnls.append(fill.pnl)

        # 3. Run grid on_candle (recalibration, new orders)
        orders = grid.on_candle(i, ts, o, h, l, c, v, indicators)
        if orders:
            exchange.cancel_strategy_orders("grid")
            for order in orders:
                exchange.place_order(order)

        # 4. Record equity
        equity = exchange.get_equity({symbol: c})
        equity_curve.append(equity)

    # Compute metrics
    metrics = compute_metrics(
        equity_curve,
        trade_pnls,
        exchange.total_fees,
    )

    return GridBacktestResult(
        params=params,
        metrics=metrics,
        start_idx=start_idx,
        end_idx=end_idx,
    )

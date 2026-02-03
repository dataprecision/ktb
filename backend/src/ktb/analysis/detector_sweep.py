"""Analysis 3: Detector parameter sweep — find optimal regime detector settings.

Sweeps the 5 RegimeDetector hysteresis parameters while using fixed (best) grid
params. For each detector param combo, runs a full gated backtest: grid ON when
detector says RANGING, OFF otherwise.

Uses the same mp.Pool initializer pattern as param_sweep.py.
"""

from __future__ import annotations

import multiprocessing as mp
import uuid
from dataclasses import dataclass
from datetime import datetime
from itertools import product
from typing import Callable

import numpy as np

from ktb.backtesting.metrics import BacktestMetrics, compute_metrics
from ktb.backtesting.simulated_exchange import SimulatedExchange
from ktb.indicators.engine import IndicatorResult
from ktb.regime.detector import RegimeDetector
from ktb.regime.types import MarketRegime, RegimeState
from ktb.strategies.grid import GridStrategy
from ktb.sweep.grid_backtest import GridSweepParams


# Module-level globals for worker processes (set by _detector_worker_init)
_dw_symbol: str = ""
_dw_timestamps: np.ndarray | None = None
_dw_opens: np.ndarray | None = None
_dw_highs: np.ndarray | None = None
_dw_lows: np.ndarray | None = None
_dw_closes: np.ndarray | None = None
_dw_volumes: np.ndarray | None = None
_dw_indicators: IndicatorResult | None = None
_dw_capital: float = 1200.0
_dw_grid_params: GridSweepParams | None = None


def _detector_worker_init(
    symbol: str,
    timestamps: np.ndarray,
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    volumes: np.ndarray,
    indicators: IndicatorResult,
    capital: float,
    grid_params: GridSweepParams,
) -> None:
    """Initialize worker process with shared data."""
    global _dw_symbol, _dw_timestamps
    global _dw_opens, _dw_highs, _dw_lows, _dw_closes, _dw_volumes
    global _dw_indicators, _dw_capital, _dw_grid_params

    _dw_symbol = symbol
    _dw_timestamps = timestamps
    _dw_opens = opens
    _dw_highs = highs
    _dw_lows = lows
    _dw_closes = closes
    _dw_volumes = volumes
    _dw_indicators = indicators
    _dw_capital = capital
    _dw_grid_params = grid_params


@dataclass
class DetectorSweepParams:
    """Parameters for one detector configuration."""

    switch_to_threshold: int
    stay_threshold: int
    confirm_candles: int
    min_hold_bars: int
    score_smooth_window: int


@dataclass
class DetectorWorkItem:
    """Single unit of work for a detector sweep worker."""

    detector_params: DetectorSweepParams


@dataclass
class DetectorSweepResult:
    """Result from one detector param combo — full-period gated backtest."""

    detector_params: DetectorSweepParams
    metrics: BacktestMetrics
    grid_on_pct: float        # What % of time the grid was active
    num_regime_switches: int  # How many times regime toggled
    total_bars: int


def _detector_worker_run(item: DetectorWorkItem) -> DetectorSweepResult:
    """Worker function for one detector param combo.

    Runs full gated backtest: grid ON when detector says RANGING, OFF otherwise.
    """
    dp = item.detector_params
    detector = RegimeDetector(
        switch_to_threshold=dp.switch_to_threshold,
        stay_threshold=dp.stay_threshold,
        confirm_candles=dp.confirm_candles,
        min_hold_bars=dp.min_hold_bars,
        score_smooth_window=dp.score_smooth_window,
    )

    gp = _dw_grid_params
    symbol = _dw_symbol
    n = len(_dw_timestamps)

    exchange = SimulatedExchange(_dw_capital)
    grid = GridStrategy(
        symbol=symbol,
        capital=_dw_capital,
        grid_range_pct=gp.grid_range_pct,
        num_levels=gp.num_levels,
        recalibrate_hours=gp.recalibrate_hours,
        recalibrate_shift_pct=gp.recalibrate_shift_pct,
        stop_loss_pct=gp.stop_loss_pct,
        min_range_pct=gp.min_range_pct,
        max_range_pct=gp.max_range_pct,
        atr_range_mult=gp.atr_range_mult,
    )

    regime_state = RegimeState()
    grid_active = False
    grid_on_bars = 0
    num_switches = 0
    prev_regime = MarketRegime.RANGING
    equity_curve: list[float] = []
    trade_pnls: list[float] = []

    for i in range(n):
        ts = _dw_timestamps[i]
        if isinstance(ts, np.datetime64):
            ts = ts.astype("datetime64[ms]").astype(datetime)
        o = _dw_opens[i]
        h = _dw_highs[i]
        l = _dw_lows[i]
        c = _dw_closes[i]
        v = _dw_volumes[i]

        # Update regime detector
        regime_state = detector.update(regime_state, _dw_indicators, i)
        current_regime = regime_state.current

        # Track regime switches
        if current_regime != prev_regime:
            num_switches += 1
            prev_regime = current_regime

        # Grid gating: ON when RANGING, OFF otherwise
        should_be_active = current_regime == MarketRegime.RANGING

        if should_be_active and not grid_active:
            # Activate grid
            grid.activate()
            grid_active = True
        elif not should_be_active and grid_active:
            # Deactivate grid — cancel all pending orders
            exchange.cancel_strategy_orders("grid")
            grid.deactivate()
            grid_active = False

        if grid_active:
            grid_on_bars += 1

        # Process candle through exchange
        fills = exchange.process_candle(symbol, ts, o, h, l, c)
        for fill in fills:
            reactive_orders = grid.on_fill(fill)
            for order in reactive_orders:
                exchange.place_order(order)
            if fill.pnl != 0:
                trade_pnls.append(fill.pnl)

        # Grid on_candle (only if active)
        if grid_active:
            orders = grid.on_candle(i, ts, o, h, l, c, v, _dw_indicators)
            if orders:
                exchange.cancel_strategy_orders("grid")
                for order in orders:
                    exchange.place_order(order)

        equity = exchange.get_equity({symbol: c})
        equity_curve.append(equity)

    metrics = compute_metrics(
        equity_curve,
        trade_pnls,
        exchange.total_fees,
    )

    return DetectorSweepResult(
        detector_params=dp,
        metrics=metrics,
        grid_on_pct=round(grid_on_bars / n * 100, 2) if n > 0 else 0.0,
        num_regime_switches=num_switches,
        total_bars=n,
    )


class DetectorParameterSweep:
    """Sweep regime detector params with grid backtest gating."""

    def __init__(
        self,
        symbol: str,
        timestamps: np.ndarray,
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
        indicators: IndicatorResult,
        grid_params: GridSweepParams,
        capital: float = 1200.0,
        workers: int | None = None,
    ):
        self.symbol = symbol
        self.timestamps = timestamps
        self.opens = opens
        self.highs = highs
        self.lows = lows
        self.closes = closes
        self.volumes = volumes
        self.indicators = indicators
        self.grid_params = grid_params
        self.capital = capital
        self.workers = workers or max(1, mp.cpu_count() - 1)
        self.sweep_id = str(uuid.uuid4())

    def run(
        self,
        detector_combos: list[DetectorSweepParams],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> list[DetectorSweepResult]:
        """Run all detector param combos using multiprocessing.

        For each combo:
        1. Run RegimeDetector bar-by-bar over full data
        2. Grid is ON when regime == RANGING, OFF otherwise
        3. Compute full-period metrics

        Args:
            detector_combos: List of detector parameter combinations
            progress_callback: Optional callback(completed, total)

        Returns:
            List of DetectorSweepResult, one per combo.
        """
        work_items = [DetectorWorkItem(detector_params=dp) for dp in detector_combos]
        total = len(work_items)

        if total == 0:
            return []

        results: list[DetectorSweepResult] = []
        completed = 0

        with mp.Pool(
            processes=self.workers,
            initializer=_detector_worker_init,
            initargs=(
                self.symbol,
                self.timestamps,
                self.opens,
                self.highs,
                self.lows,
                self.closes,
                self.volumes,
                self.indicators,
                self.capital,
                self.grid_params,
            ),
        ) as pool:
            for result in pool.imap_unordered(
                _detector_worker_run,
                work_items,
                chunksize=max(1, total // (self.workers * 4)),
            ):
                results.append(result)
                completed += 1
                if progress_callback and completed % 50 == 0:
                    progress_callback(completed, total)

        if progress_callback:
            progress_callback(total, total)

        return results


def generate_detector_combos(
    switch_to_thresholds: list[int] | None = None,
    stay_thresholds: list[int] | None = None,
    confirm_candles_list: list[int] | None = None,
    min_hold_bars_list: list[int] | None = None,
    score_smooth_windows: list[int] | None = None,
) -> list[DetectorSweepParams]:
    """Generate all detector parameter combinations.

    Defaults: 5 x 5 x 4 x 4 x 4 = 1,600 combos
    """
    if switch_to_thresholds is None:
        switch_to_thresholds = [60, 70, 75, 80, 85]
    if stay_thresholds is None:
        stay_thresholds = [25, 30, 35, 40, 45]
    if confirm_candles_list is None:
        confirm_candles_list = [2, 3, 4, 5]
    if min_hold_bars_list is None:
        min_hold_bars_list = [12, 18, 24, 36]
    if score_smooth_windows is None:
        score_smooth_windows = [4, 6, 8, 10]

    combos: list[DetectorSweepParams] = []
    for sw, st, cc, mh, ssw in product(
        switch_to_thresholds,
        stay_thresholds,
        confirm_candles_list,
        min_hold_bars_list,
        score_smooth_windows,
    ):
        # Skip invalid combos: stay must be < switch_to
        if st >= sw:
            continue
        combos.append(DetectorSweepParams(
            switch_to_threshold=sw,
            stay_threshold=st,
            confirm_candles=cc,
            min_hold_bars=mh,
            score_smooth_window=ssw,
        ))

    return combos

"""Parameter sweep orchestrator — multiprocessing over grid param combos × time periods.

Key optimization: indicators computed once on the full 5-year array (~11K candles).
Each of the 2,400 worker runs indexes into shared numpy arrays — no redundant TA-Lib
computation.

Worker pattern: mp.Pool.initializer stores numpy arrays as module globals in each
worker process to avoid re-serializing 11K candles per work item.
"""

from __future__ import annotations

import multiprocessing as mp
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

import numpy as np

from ktb.indicators.engine import IndicatorEngine, IndicatorResult
from ktb.sweep.grid_backtest import GridBacktestResult, GridSweepParams, run_grid_backtest
from ktb.sweep.market_conditions import MarketCondition, analyze_period

# Module-level globals for worker processes (set by _worker_init)
_worker_symbol: str = ""
_worker_timestamps: np.ndarray | None = None
_worker_opens: np.ndarray | None = None
_worker_highs: np.ndarray | None = None
_worker_lows: np.ndarray | None = None
_worker_closes: np.ndarray | None = None
_worker_volumes: np.ndarray | None = None
_worker_indicators: IndicatorResult | None = None
_worker_capital: float = 1200.0


def _worker_init(
    symbol: str,
    timestamps: np.ndarray,
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    volumes: np.ndarray,
    indicators: IndicatorResult,
    capital: float,
) -> None:
    """Initialize worker process with shared data."""
    global _worker_symbol, _worker_timestamps
    global _worker_opens, _worker_highs, _worker_lows, _worker_closes, _worker_volumes
    global _worker_indicators, _worker_capital

    _worker_symbol = symbol
    _worker_timestamps = timestamps
    _worker_opens = opens
    _worker_highs = highs
    _worker_lows = lows
    _worker_closes = closes
    _worker_volumes = volumes
    _worker_indicators = indicators
    _worker_capital = capital


@dataclass
class WorkItem:
    """Single unit of work for a worker process."""

    params: GridSweepParams
    start_idx: int
    end_idx: int
    period_label: str
    market_condition: MarketCondition


@dataclass
class SweepResult:
    """Result from one work item."""

    backtest: GridBacktestResult
    period_label: str
    market_condition: MarketCondition


def _worker_run(item: WorkItem) -> SweepResult:
    """Worker function — runs one grid backtest."""
    result = run_grid_backtest(
        symbol=_worker_symbol,
        timestamps=_worker_timestamps,
        opens=_worker_opens,
        highs=_worker_highs,
        lows=_worker_lows,
        closes=_worker_closes,
        volumes=_worker_volumes,
        indicators=_worker_indicators,
        start_idx=item.start_idx,
        end_idx=item.end_idx,
        params=item.params,
        capital=_worker_capital,
    )
    return SweepResult(
        backtest=result,
        period_label=item.period_label,
        market_condition=item.market_condition,
    )


@dataclass
class PeriodInfo:
    """Info about a time period (quarter)."""

    label: str  # e.g. "2021-Q1"
    start_idx: int
    end_idx: int
    start_date: datetime
    end_date: datetime
    market_condition: MarketCondition


class ParameterSweep:
    """Orchestrates grid strategy parameter sweep across time periods."""

    def __init__(
        self,
        symbol: str,
        timestamps: list[datetime],
        opens: np.ndarray,
        highs: np.ndarray,
        lows: np.ndarray,
        closes: np.ndarray,
        volumes: np.ndarray,
        capital: float = 1200.0,
        workers: int | None = None,
        quarter_months: int = 3,
    ):
        self.symbol = symbol
        self.timestamps = np.array(timestamps)
        self.opens = opens
        self.highs = highs
        self.lows = lows
        self.closes = closes
        self.volumes = volumes
        self.capital = capital
        self.workers = workers or max(1, mp.cpu_count() - 1)
        self.quarter_months = quarter_months
        self.sweep_id = str(uuid.uuid4())

        # Compute indicators once
        engine = IndicatorEngine()
        self.indicators = engine.compute_full(opens, highs, lows, closes, volumes)

    def compute_periods(self) -> list[PeriodInfo]:
        """Compute quarter boundaries and market condition labels."""
        periods: list[PeriodInfo] = []
        n = len(self.timestamps)
        if n == 0:
            return periods

        ts_list = self.timestamps.tolist()

        # Group candles into quarters
        current_start = 0
        current_q_year = ts_list[0].year
        current_q = (ts_list[0].month - 1) // self.quarter_months + 1

        for i in range(1, n):
            ts = ts_list[i]
            q_year = ts.year
            q = (ts.month - 1) // self.quarter_months + 1

            if q_year != current_q_year or q != current_q:
                # End of current quarter — finalize it
                end_idx = i  # exclusive
                if end_idx - current_start >= 10:  # Need enough candles for meaningful test
                    condition = analyze_period(
                        self.closes, self.indicators, current_start, end_idx,
                    )
                    label = f"{current_q_year}-Q{current_q}"
                    periods.append(PeriodInfo(
                        label=label,
                        start_idx=current_start,
                        end_idx=end_idx,
                        start_date=ts_list[current_start],
                        end_date=ts_list[end_idx - 1],
                        market_condition=condition,
                    ))

                current_start = i
                current_q_year = q_year
                current_q = q

        # Final partial quarter
        end_idx = n
        if end_idx - current_start >= 10:
            condition = analyze_period(
                self.closes, self.indicators, current_start, end_idx,
            )
            label = f"{current_q_year}-Q{current_q}"
            periods.append(PeriodInfo(
                label=label,
                start_idx=current_start,
                end_idx=end_idx,
                start_date=ts_list[current_start],
                end_date=ts_list[end_idx - 1],
                market_condition=condition,
            ))

        return periods

    def run(
        self,
        param_combos: list[GridSweepParams],
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> list[SweepResult]:
        """Run all param combos across all periods using multiprocessing.

        Args:
            param_combos: List of parameter combinations to test
            progress_callback: Optional callback(completed, total) for progress reporting

        Returns:
            List of SweepResult (one per combo × period)
        """
        periods = self.compute_periods()

        # Build work items
        work_items: list[WorkItem] = []
        for params in param_combos:
            for period in periods:
                work_items.append(WorkItem(
                    params=params,
                    start_idx=period.start_idx,
                    end_idx=period.end_idx,
                    period_label=period.label,
                    market_condition=period.market_condition,
                ))

        total = len(work_items)
        if total == 0:
            return []

        results: list[SweepResult] = []
        completed = 0

        # Use multiprocessing pool with initializer pattern
        with mp.Pool(
            processes=self.workers,
            initializer=_worker_init,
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
            ),
        ) as pool:
            for result in pool.imap_unordered(_worker_run, work_items, chunksize=max(1, total // (self.workers * 4))):
                results.append(result)
                completed += 1
                if progress_callback and completed % 100 == 0:
                    progress_callback(completed, total)

        # Final progress callback
        if progress_callback:
            progress_callback(total, total)

        return results


def generate_param_combos(
    grid_range_pcts: list[float] | None = None,
    num_levels_list: list[int] | None = None,
    stop_loss_pcts: list[float] | None = None,
) -> list[GridSweepParams]:
    """Generate all parameter combinations for the sweep.

    Defaults to the standard sweep grid from the plan.
    """
    if grid_range_pcts is None:
        grid_range_pcts = [0.04, 0.06, 0.08, 0.10, 0.12, 0.15]
    if num_levels_list is None:
        num_levels_list = [15, 25, 35, 50]
    if stop_loss_pcts is None:
        stop_loss_pcts = [0.05, 0.08, 0.12, 0.15, 0.20]

    combos: list[GridSweepParams] = []
    for grp in grid_range_pcts:
        for nl in num_levels_list:
            for slp in stop_loss_pcts:
                combos.append(GridSweepParams(
                    grid_range_pct=grp,
                    num_levels=nl,
                    stop_loss_pct=slp,
                ))
    return combos

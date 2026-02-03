"""Tests for grid-only backtest engine."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from ktb.indicators.engine import IndicatorEngine
from ktb.sweep.grid_backtest import GridBacktestResult, GridSweepParams, run_grid_backtest


def _make_candle_data(n: int = 500, base_price: float = 50000.0, volatility: float = 0.02):
    """Generate synthetic OHLCV data for testing."""
    np.random.seed(42)
    start = datetime(2023, 1, 1, tzinfo=timezone.utc)
    timestamps = [start + timedelta(hours=4 * i) for i in range(n)]

    # Random walk for close prices
    returns = np.random.normal(0, volatility, n)
    closes = np.zeros(n)
    closes[0] = base_price
    for i in range(1, n):
        closes[i] = closes[i - 1] * (1 + returns[i])

    # Generate OHLV from close
    noise = np.random.uniform(0.001, 0.01, n)
    opens = closes * (1 + np.random.normal(0, 0.003, n))
    highs = np.maximum(opens, closes) * (1 + noise)
    lows = np.minimum(opens, closes) * (1 - noise)
    volumes = np.random.uniform(100, 1000, n)

    return timestamps, opens, highs, lows, closes, volumes


class TestGridSweepParams:
    def test_default_params(self):
        p = GridSweepParams(grid_range_pct=0.10, num_levels=35, stop_loss_pct=0.08)
        assert p.atr_range_mult == 6.0
        assert p.recalibrate_hours == 24
        assert p.recalibrate_shift_pct == 0.08
        assert p.min_range_pct == 0.04
        assert p.max_range_pct == 0.12


class TestRunGridBacktest:
    def test_returns_result(self):
        timestamps, opens, highs, lows, closes, volumes = _make_candle_data(300)
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)

        params = GridSweepParams(grid_range_pct=0.10, num_levels=35, stop_loss_pct=0.08)

        result = run_grid_backtest(
            symbol="BTC/USDT",
            timestamps=np.array(timestamps),
            opens=opens,
            highs=highs,
            lows=lows,
            closes=closes,
            volumes=volumes,
            indicators=indicators,
            start_idx=50,  # Skip warmup
            end_idx=300,
            params=params,
            capital=1200.0,
        )

        assert isinstance(result, GridBacktestResult)
        assert result.params is params
        assert result.start_idx == 50
        assert result.end_idx == 300
        assert result.metrics.final_equity > 0
        assert result.metrics.total_fees >= 0

    def test_different_params_different_results(self):
        timestamps, opens, highs, lows, closes, volumes = _make_candle_data(300)
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)

        params_tight = GridSweepParams(grid_range_pct=0.04, num_levels=50, stop_loss_pct=0.05)
        params_wide = GridSweepParams(grid_range_pct=0.15, num_levels=15, stop_loss_pct=0.20)

        result_tight = run_grid_backtest(
            symbol="BTC/USDT",
            timestamps=np.array(timestamps),
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            indicators=indicators,
            start_idx=50, end_idx=300,
            params=params_tight,
            capital=1200.0,
        )

        result_wide = run_grid_backtest(
            symbol="BTC/USDT",
            timestamps=np.array(timestamps),
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            indicators=indicators,
            start_idx=50, end_idx=300,
            params=params_wide,
            capital=1200.0,
        )

        # Different params should generally produce different trade counts
        # (not guaranteed but highly likely with these extreme differences)
        assert result_tight.metrics.total_trades != result_wide.metrics.total_trades or \
               result_tight.metrics.final_equity != result_wide.metrics.final_equity

    def test_short_period(self):
        """Backtest should handle short periods gracefully."""
        timestamps, opens, highs, lows, closes, volumes = _make_candle_data(100)
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)

        params = GridSweepParams(grid_range_pct=0.10, num_levels=20, stop_loss_pct=0.10)

        result = run_grid_backtest(
            symbol="BTC/USDT",
            timestamps=np.array(timestamps),
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            indicators=indicators,
            start_idx=50, end_idx=80,  # Only 30 candles
            params=params,
            capital=1200.0,
        )

        assert result.metrics.final_equity > 0

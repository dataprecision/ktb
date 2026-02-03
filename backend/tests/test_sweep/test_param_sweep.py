"""Tests for parameter sweep orchestrator."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from ktb.sweep.grid_backtest import GridSweepParams
from ktb.sweep.param_sweep import ParameterSweep, PeriodInfo, generate_param_combos


def _make_candle_data(n: int = 600, start_year: int = 2023):
    """Generate synthetic OHLCV data spanning multiple quarters."""
    np.random.seed(42)
    start = datetime(start_year, 1, 1, tzinfo=timezone.utc)
    timestamps = [start + timedelta(hours=4 * i) for i in range(n)]

    returns = np.random.normal(0, 0.015, n)
    closes = np.zeros(n)
    closes[0] = 50000.0
    for i in range(1, n):
        closes[i] = closes[i - 1] * (1 + returns[i])

    noise = np.random.uniform(0.001, 0.01, n)
    opens = closes * (1 + np.random.normal(0, 0.003, n))
    highs = np.maximum(opens, closes) * (1 + noise)
    lows = np.minimum(opens, closes) * (1 - noise)
    volumes = np.random.uniform(100, 1000, n)

    return timestamps, opens, highs, lows, closes, volumes


class TestGenerateParamCombos:
    def test_default_combos(self):
        combos = generate_param_combos()
        assert len(combos) == 120  # 6 * 4 * 5

    def test_custom_combos(self):
        combos = generate_param_combos(
            grid_range_pcts=[0.05, 0.10],
            num_levels_list=[20, 40],
            stop_loss_pcts=[0.10],
        )
        assert len(combos) == 4  # 2 * 2 * 1

    def test_combo_types(self):
        combos = generate_param_combos()
        for c in combos:
            assert isinstance(c, GridSweepParams)
            assert c.grid_range_pct > 0
            assert c.num_levels > 0
            assert c.stop_loss_pct > 0


class TestParameterSweep:
    def test_compute_periods(self):
        timestamps, opens, highs, lows, closes, volumes = _make_candle_data(600)

        sweep = ParameterSweep(
            symbol="BTC/USDT",
            timestamps=timestamps,
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            capital=1200.0,
            workers=1,
        )

        periods = sweep.compute_periods()
        assert len(periods) > 0

        for p in periods:
            assert isinstance(p, PeriodInfo)
            assert p.start_idx < p.end_idx
            assert p.market_condition is not None
            assert "Q" in p.label

    def test_sweep_id_is_uuid(self):
        timestamps, opens, highs, lows, closes, volumes = _make_candle_data(100)
        sweep = ParameterSweep(
            symbol="BTC/USDT",
            timestamps=timestamps,
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
        )
        assert len(sweep.sweep_id) == 36  # UUID format

    def test_run_small_sweep(self):
        """Integration test — run a tiny sweep (2 combos × N periods)."""
        timestamps, opens, highs, lows, closes, volumes = _make_candle_data(600)

        sweep = ParameterSweep(
            symbol="BTC/USDT",
            timestamps=timestamps,
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            capital=1200.0,
            workers=1,
        )

        combos = [
            GridSweepParams(grid_range_pct=0.08, num_levels=25, stop_loss_pct=0.10),
            GridSweepParams(grid_range_pct=0.12, num_levels=35, stop_loss_pct=0.15),
        ]

        results = sweep.run(combos)
        periods = sweep.compute_periods()
        assert len(results) == 2 * len(periods)

        for r in results:
            assert r.backtest.metrics.final_equity > 0
            assert r.period_label is not None
            assert r.market_condition is not None

    def test_progress_callback(self):
        timestamps, opens, highs, lows, closes, volumes = _make_candle_data(600)

        sweep = ParameterSweep(
            symbol="BTC/USDT",
            timestamps=timestamps,
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            capital=1200.0,
            workers=1,
        )

        combos = [
            GridSweepParams(grid_range_pct=0.10, num_levels=20, stop_loss_pct=0.10),
        ]

        progress_calls = []
        def on_progress(completed, total):
            progress_calls.append((completed, total))

        results = sweep.run(combos, progress_callback=on_progress)

        # Should have at least the final progress call
        assert len(progress_calls) > 0
        last_completed, last_total = progress_calls[-1]
        assert last_completed == last_total

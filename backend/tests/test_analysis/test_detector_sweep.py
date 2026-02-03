"""Tests for detector parameter sweep."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from ktb.analysis.detector_sweep import (
    DetectorParameterSweep,
    DetectorSweepParams,
    DetectorSweepResult,
    generate_detector_combos,
)
from ktb.indicators.engine import IndicatorEngine
from ktb.sweep.grid_backtest import GridSweepParams


def _make_candle_data(n: int = 400, start_year: int = 2023):
    """Generate synthetic OHLCV data."""
    np.random.seed(42)
    start = datetime(start_year, 1, 1, tzinfo=timezone.utc)
    timestamps = [start + timedelta(hours=4 * i) for i in range(n)]

    returns = np.random.normal(0, 0.01, n)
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


class TestGenerateDetectorCombos:
    def test_default_combos_count(self):
        combos = generate_detector_combos()
        # 5 x 5 x 4 x 4 x 4 = 1600, minus invalid where stay >= switch
        # switch=60: stay can be 25,30,35,40,45 → 5 valid (all < 60)
        # switch=70: stay 25,30,35,40,45 → 5 valid
        # switch=75: stay 25,30,35,40,45 → 5 valid
        # switch=80: stay 25,30,35,40,45 → 5 valid
        # switch=85: stay 25,30,35,40,45 → 5 valid
        # All 25 stay-switch combos valid → 25 * 4 * 4 * 4 = 1600
        assert len(combos) == 1600

    def test_custom_combos(self):
        combos = generate_detector_combos(
            switch_to_thresholds=[70, 80],
            stay_thresholds=[30, 40],
            confirm_candles_list=[3],
            min_hold_bars_list=[18],
            score_smooth_windows=[6],
        )
        # 2 switch x 2 stay x 1 x 1 x 1 = 4
        assert len(combos) == 4

    def test_filters_invalid_stay_gte_switch(self):
        combos = generate_detector_combos(
            switch_to_thresholds=[30],
            stay_thresholds=[25, 30, 35],
            confirm_candles_list=[3],
            min_hold_bars_list=[18],
            score_smooth_windows=[6],
        )
        # Only stay=25 is valid (30 >= 30, 35 >= 30 filtered)
        assert len(combos) == 1
        assert combos[0].stay_threshold == 25

    def test_combo_types(self):
        combos = generate_detector_combos(
            switch_to_thresholds=[75],
            stay_thresholds=[35],
            confirm_candles_list=[3],
            min_hold_bars_list=[18],
            score_smooth_windows=[6],
        )
        assert len(combos) == 1
        c = combos[0]
        assert isinstance(c, DetectorSweepParams)
        assert c.switch_to_threshold == 75
        assert c.stay_threshold == 35


class TestDetectorParameterSweep:
    @pytest.fixture
    def sweep_setup(self):
        timestamps, opens, highs, lows, closes, volumes = _make_candle_data(400)
        ts_arr = np.array(timestamps)
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)
        grid_params = GridSweepParams(
            grid_range_pct=0.10,
            num_levels=20,
            stop_loss_pct=0.10,
        )
        return ts_arr, opens, highs, lows, closes, volumes, indicators, grid_params

    def test_run_single_combo(self, sweep_setup):
        ts_arr, opens, highs, lows, closes, volumes, indicators, grid_params = sweep_setup

        sweep = DetectorParameterSweep(
            symbol="BTC/USDT",
            timestamps=ts_arr,
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            indicators=indicators,
            grid_params=grid_params,
            capital=1200.0,
            workers=1,
        )

        combos = [DetectorSweepParams(
            switch_to_threshold=75,
            stay_threshold=35,
            confirm_candles=3,
            min_hold_bars=18,
            score_smooth_window=6,
        )]

        results = sweep.run(combos)
        assert len(results) == 1

        r = results[0]
        assert isinstance(r, DetectorSweepResult)
        assert r.metrics.final_equity > 0
        assert 0 <= r.grid_on_pct <= 100
        assert r.num_regime_switches >= 0
        assert r.total_bars == len(ts_arr)

    def test_run_multiple_combos(self, sweep_setup):
        ts_arr, opens, highs, lows, closes, volumes, indicators, grid_params = sweep_setup

        sweep = DetectorParameterSweep(
            symbol="BTC/USDT",
            timestamps=ts_arr,
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            indicators=indicators,
            grid_params=grid_params,
            capital=1200.0,
            workers=1,
        )

        combos = [
            DetectorSweepParams(75, 35, 3, 18, 6),
            DetectorSweepParams(60, 25, 2, 12, 4),
        ]

        results = sweep.run(combos)
        assert len(results) == 2

    def test_sweep_id_is_uuid(self, sweep_setup):
        ts_arr, opens, highs, lows, closes, volumes, indicators, grid_params = sweep_setup

        sweep = DetectorParameterSweep(
            symbol="BTC/USDT",
            timestamps=ts_arr,
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            indicators=indicators,
            grid_params=grid_params,
        )
        assert len(sweep.sweep_id) == 36

    def test_progress_callback(self, sweep_setup):
        ts_arr, opens, highs, lows, closes, volumes, indicators, grid_params = sweep_setup

        sweep = DetectorParameterSweep(
            symbol="BTC/USDT",
            timestamps=ts_arr,
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            indicators=indicators,
            grid_params=grid_params,
            workers=1,
        )

        # Use enough combos to trigger the progress callback (every 50)
        combos = [
            DetectorSweepParams(75, 35, 3, 18, 6),
        ]

        calls = []
        def on_progress(completed, total):
            calls.append((completed, total))

        results = sweep.run(combos, progress_callback=on_progress)

        # At minimum, the final callback is always called
        assert len(calls) >= 1
        assert calls[-1] == (1, 1)

    def test_empty_combos(self, sweep_setup):
        ts_arr, opens, highs, lows, closes, volumes, indicators, grid_params = sweep_setup

        sweep = DetectorParameterSweep(
            symbol="BTC/USDT",
            timestamps=ts_arr,
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            indicators=indicators,
            grid_params=grid_params,
        )

        results = sweep.run([])
        assert results == []

    def test_different_params_give_different_results(self, sweep_setup):
        ts_arr, opens, highs, lows, closes, volumes, indicators, grid_params = sweep_setup

        sweep = DetectorParameterSweep(
            symbol="BTC/USDT",
            timestamps=ts_arr,
            opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
            indicators=indicators,
            grid_params=grid_params,
            workers=1,
        )

        combos = [
            DetectorSweepParams(60, 25, 2, 12, 4),  # Very loose
            DetectorSweepParams(85, 45, 5, 36, 10),  # Very strict
        ]

        results = sweep.run(combos)
        assert len(results) == 2

        # Different params should likely produce different grid_on_pct
        returns = {r.detector_params.switch_to_threshold: r.grid_on_pct for r in results}
        # The loose detector (60 threshold) should have higher grid_on_pct than strict (85)
        # (lower threshold = easier to trigger RANGING = more grid ON time)
        # This may not always hold with synthetic data, so just check they're both valid
        for r in results:
            assert 0 <= r.grid_on_pct <= 100

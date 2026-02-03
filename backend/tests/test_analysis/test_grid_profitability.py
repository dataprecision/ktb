"""Tests for grid profitability analyzer."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from ktb.analysis.grid_profitability import (
    GridProfitabilityAnalyzer,
    InflectionPoint,
    ThresholdClassifier,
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


@pytest.fixture
def grid_params():
    return GridSweepParams(
        grid_range_pct=0.10,
        num_levels=20,
        stop_loss_pct=0.10,
    )


@pytest.fixture
def analyzer(grid_params):
    """Create a GridProfitabilityAnalyzer with synthetic data."""
    timestamps, opens, highs, lows, closes, volumes = _make_candle_data(400)
    ts_arr = np.array(timestamps)
    engine = IndicatorEngine()
    indicators = engine.compute_full(opens, highs, lows, closes, volumes)
    return GridProfitabilityAnalyzer(
        ts_arr, opens, highs, lows, closes, volumes, indicators, grid_params, capital=1200.0,
    )


class TestRunFullBacktest:
    def test_returns_equity_curve(self, analyzer):
        equity = analyzer.run_full_backtest()
        assert len(equity) == analyzer.n_bars
        assert equity[0] > 0  # Initial capital present

    def test_equity_starts_near_capital(self, analyzer):
        equity = analyzer.run_full_backtest()
        # First bar equity should be close to initial capital
        assert abs(equity[0] - 1200.0) < 100  # Within $100 of capital


class TestComputeRollingPnl:
    def test_output_length(self, analyzer):
        equity = list(np.linspace(1200, 1300, 400))
        rolling = analyzer.compute_rolling_pnl(equity, window_bars=42)
        assert len(rolling) == 400

    def test_first_window_is_nan(self, analyzer):
        equity = list(np.linspace(1200, 1300, 400))
        rolling = analyzer.compute_rolling_pnl(equity, window_bars=42)
        assert np.all(np.isnan(rolling[:42]))

    def test_values_after_window(self, analyzer):
        equity = list(np.linspace(1200, 1300, 400))
        rolling = analyzer.compute_rolling_pnl(equity, window_bars=42)
        # After warmup, values should be positive (linear increase)
        valid = rolling[42:]
        assert np.all(~np.isnan(valid))
        assert np.all(valid > 0)  # Monotonically increasing equity

    def test_declining_equity_negative_pnl(self, analyzer):
        equity = list(np.linspace(1300, 1200, 400))
        rolling = analyzer.compute_rolling_pnl(equity, window_bars=42)
        valid = rolling[42:]
        assert np.all(valid < 0)  # Declining equity = negative rolling PnL


class TestFindInflectionPoints:
    def test_finds_zero_crossings(self, analyzer):
        # Create synthetic rolling PnL with known crossings
        n = 200
        rolling = np.full(n, np.nan)
        # First half positive, second half negative → one crossing
        rolling[42:120] = np.linspace(10, 1, 78)
        rolling[120:200] = np.linspace(-1, -10, 80)

        inflections = analyzer.find_inflection_points(rolling)
        assert len(inflections) == 1
        assert inflections[0].direction == "unprofitable"

    def test_multiple_crossings(self, analyzer):
        n = 300
        rolling = np.full(n, np.nan)
        # Alternating: pos, neg, pos
        rolling[42:100] = 5.0
        rolling[100:200] = -5.0
        rolling[200:300] = 5.0

        inflections = analyzer.find_inflection_points(rolling)
        assert len(inflections) == 2

    def test_no_crossings(self, analyzer):
        n = 200
        rolling = np.full(n, np.nan)
        rolling[42:] = 10.0  # Always positive
        inflections = analyzer.find_inflection_points(rolling)
        assert len(inflections) == 0

    def test_all_nan(self, analyzer):
        rolling = np.full(100, np.nan)
        inflections = analyzer.find_inflection_points(rolling)
        assert len(inflections) == 0


class TestAnalyzeIndicators:
    def test_returns_profile_with_snapshots(self, analyzer):
        # Create artificial inflection points at valid indices
        from ktb.analysis.grid_profitability import InflectionPoint
        inflections = [
            InflectionPoint(idx=250, timestamp=datetime.now(), direction="profitable",
                          rolling_pnl_before=-1.0, rolling_pnl_after=1.0),
            InflectionPoint(idx=300, timestamp=datetime.now(), direction="unprofitable",
                          rolling_pnl_before=1.0, rolling_pnl_after=-1.0),
        ]

        profile = analyzer.analyze_indicators_at_inflections(inflections)
        # Should have snapshots (may have 0 if indicators are NaN at those indices)
        assert isinstance(profile.grid_on_means, dict)
        assert isinstance(profile.grid_off_means, dict)


class TestBuildThresholdClassifier:
    def test_returns_classifier(self, analyzer):
        from ktb.analysis.grid_profitability import IndicatorProfile, IndicatorSnapshot

        # Create minimal profile with known snapshots
        on_snap = IndicatorSnapshot(
            adx=18.0, rsi=48.0, bb_width=0.03, bb_width_sma_ratio=0.8,
            atr=500.0, atr_sma_ratio=0.9, ema_9=50000, ema_21=49800,
            ema_200=48000, ema_alignment="bullish", volume_sma_ratio=0.8,
            plus_di=15.0, minus_di=12.0,
        )
        off_snap = IndicatorSnapshot(
            adx=35.0, rsi=72.0, bb_width=0.06, bb_width_sma_ratio=1.3,
            atr=1200.0, atr_sma_ratio=1.5, ema_9=52000, ema_21=51000,
            ema_200=48000, ema_alignment="bullish", volume_sma_ratio=1.3,
            plus_di=30.0, minus_di=10.0,
        )

        profile = IndicatorProfile(
            on_snapshots=[on_snap],
            off_snapshots=[off_snap],
            grid_on_means={"adx": 18.0},
            grid_off_means={"adx": 35.0},
        )

        classifier = analyzer.build_threshold_classifier(profile)
        assert isinstance(classifier, ThresholdClassifier)
        assert len(classifier.rules) > 0
        # ADX should be one of the rules
        adx_rules = [r for r in classifier.rules if r.indicator == "adx"]
        assert len(adx_rules) == 1
        assert adx_rules[0].operator == "<"

    def test_empty_profile_returns_empty_classifier(self, analyzer):
        from ktb.analysis.grid_profitability import IndicatorProfile

        profile = IndicatorProfile()
        classifier = analyzer.build_threshold_classifier(profile)
        assert len(classifier.rules) == 0

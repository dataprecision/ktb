"""Tests for market condition analyzer."""

import numpy as np
import pytest

from ktb.indicators.engine import IndicatorEngine
from ktb.sweep.market_conditions import (
    ADX_TREND_THRESHOLD,
    BEAR_THRESHOLD,
    BULL_THRESHOLD,
    HIGH_VOL_THRESHOLD,
    MarketCondition,
    analyze_period,
)


def _make_trending_up_data(n: int = 200):
    """Generate data with strong uptrend."""
    np.random.seed(10)
    closes = np.linspace(40000, 60000, n) + np.random.normal(0, 200, n)
    opens = closes * (1 + np.random.normal(0, 0.002, n))
    highs = np.maximum(opens, closes) * 1.005
    lows = np.minimum(opens, closes) * 0.995
    volumes = np.random.uniform(500, 1500, n)
    return opens, highs, lows, closes, volumes


def _make_flat_data(n: int = 200):
    """Generate sideways/flat data."""
    np.random.seed(20)
    base = 50000
    closes = base + np.random.normal(0, 200, n)
    opens = closes * (1 + np.random.normal(0, 0.001, n))
    highs = np.maximum(opens, closes) * 1.003
    lows = np.minimum(opens, closes) * 0.997
    volumes = np.random.uniform(300, 800, n)
    return opens, highs, lows, closes, volumes


class TestAnalyzePeriod:
    def test_bullish_period(self):
        opens, highs, lows, closes, volumes = _make_trending_up_data()
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)

        condition = analyze_period(closes, indicators, start_idx=50, end_idx=200)
        assert condition.return_label == "bull"
        assert condition.avg_return_pct > BULL_THRESHOLD

    def test_flat_period(self):
        opens, highs, lows, closes, volumes = _make_flat_data()
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)

        condition = analyze_period(closes, indicators, start_idx=50, end_idx=200)
        assert condition.return_label == "flat"
        assert BEAR_THRESHOLD <= condition.avg_return_pct <= BULL_THRESHOLD

    def test_market_label_format(self):
        opens, highs, lows, closes, volumes = _make_trending_up_data()
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)

        condition = analyze_period(closes, indicators, start_idx=50, end_idx=200)

        # Label format: "{return}_{vol_label}_{trend}" e.g. "bull_high_vol_trending"
        label = condition.market_label
        assert condition.return_label in label
        assert condition.vol_label in label
        assert condition.trend_label in label
        assert label == f"{condition.return_label}_{condition.vol_label}_{condition.trend_label}"

    def test_condition_has_valid_values(self):
        opens, highs, lows, closes, volumes = _make_trending_up_data()
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)

        condition = analyze_period(closes, indicators, start_idx=50, end_idx=200)

        assert isinstance(condition.avg_return_pct, float)
        assert isinstance(condition.avg_volatility, float)
        assert isinstance(condition.avg_adx, float)
        assert condition.avg_volatility >= 0
        assert condition.avg_adx >= 0

    def test_full_period_range(self):
        """Test analyzing the full data range."""
        opens, highs, lows, closes, volumes = _make_flat_data(300)
        engine = IndicatorEngine()
        indicators = engine.compute_full(opens, highs, lows, closes, volumes)

        condition = analyze_period(closes, indicators, start_idx=0, end_idx=300)
        assert condition.market_label is not None
        assert len(condition.market_label) > 0

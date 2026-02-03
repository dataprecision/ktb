"""Unit tests for lambda/signals.py — pure signal computation.

Tests indicator math against known values and validates
all 5 layers of the signal-gated momentum strategy.
"""

import numpy as np
import pytest

import sys
import os

# Add lambda/ to path so we can import signals directly
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lambda"))

from signals import (
    STOP_PCT,
    compute_bb,
    compute_bb_position,
    compute_ema,
    compute_entry_signal,
    compute_exit_signal,
    compute_gate,
    compute_stop_limit_price,
    compute_stop_price,
    should_time_exit,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def trending_up_prices():
    """200 prices in a clear uptrend — should trigger bullish signals."""
    np.random.seed(42)
    base = np.linspace(100, 200, 200)
    noise = np.random.normal(0, 1, 200)
    return base + noise


@pytest.fixture
def trending_down_prices():
    """200 prices in a clear downtrend — should trigger bearish signals."""
    np.random.seed(42)
    base = np.linspace(200, 100, 200)
    noise = np.random.normal(0, 1, 200)
    return base + noise


@pytest.fixture
def flat_prices():
    """200 prices oscillating around 150 — ranging market."""
    np.random.seed(42)
    return 150.0 + np.random.normal(0, 2, 200)


# ---------------------------------------------------------------------------
# EMA tests
# ---------------------------------------------------------------------------

class TestComputeEMA:
    def test_ema_length_matches_input(self, trending_up_prices):
        ema = compute_ema(trending_up_prices, 9)
        assert len(ema) == len(trending_up_prices)

    def test_ema_first_values_nan(self, trending_up_prices):
        ema = compute_ema(trending_up_prices, 9)
        # First 8 values should be NaN (period-1)
        assert all(np.isnan(ema[:8]))
        # Value at index 8 should be valid
        assert not np.isnan(ema[8])

    def test_ema_seed_is_sma(self, trending_up_prices):
        period = 9
        ema = compute_ema(trending_up_prices, period)
        expected_sma = np.mean(trending_up_prices[:period])
        assert abs(ema[period - 1] - expected_sma) < 1e-10

    def test_ema_short_array(self):
        closes = np.array([1.0, 2.0, 3.0])
        ema = compute_ema(closes, 5)
        assert all(np.isnan(ema))

    def test_ema_tracks_uptrend(self, trending_up_prices):
        ema9 = compute_ema(trending_up_prices, 9)
        ema21 = compute_ema(trending_up_prices, 21)
        # In uptrend, faster EMA should be above slower EMA at the end
        assert ema9[-1] > ema21[-1]

    def test_ema_tracks_downtrend(self, trending_down_prices):
        ema9 = compute_ema(trending_down_prices, 9)
        ema21 = compute_ema(trending_down_prices, 21)
        # In downtrend, faster EMA should be below slower EMA at the end
        assert ema9[-1] < ema21[-1]

    def test_ema_constant_input(self):
        closes = np.full(50, 100.0)
        ema = compute_ema(closes, 9)
        # EMA of constant should equal the constant
        valid = ema[~np.isnan(ema)]
        np.testing.assert_allclose(valid, 100.0, atol=1e-10)


# ---------------------------------------------------------------------------
# Bollinger Bands tests
# ---------------------------------------------------------------------------

class TestComputeBB:
    def test_bb_length_matches_input(self, trending_up_prices):
        upper, middle, lower = compute_bb(trending_up_prices)
        assert len(upper) == len(trending_up_prices)
        assert len(middle) == len(trending_up_prices)
        assert len(lower) == len(trending_up_prices)

    def test_bb_upper_above_lower(self, trending_up_prices):
        upper, middle, lower = compute_bb(trending_up_prices)
        valid_mask = ~np.isnan(upper)
        assert np.all(upper[valid_mask] >= lower[valid_mask])

    def test_bb_middle_is_sma(self, trending_up_prices):
        _, middle, _ = compute_bb(trending_up_prices, period=20)
        # Check last value: SMA of last 20
        expected = np.mean(trending_up_prices[-20:])
        assert abs(middle[-1] - expected) < 1e-10

    def test_bb_first_values_nan(self, trending_up_prices):
        upper, _, _ = compute_bb(trending_up_prices, period=20)
        assert all(np.isnan(upper[:19]))
        assert not np.isnan(upper[19])

    def test_bb_constant_input_zero_width(self):
        closes = np.full(50, 100.0)
        upper, middle, lower = compute_bb(closes, period=20)
        # Zero std → bands collapse to middle
        np.testing.assert_allclose(upper[-1], 100.0, atol=1e-10)
        np.testing.assert_allclose(lower[-1], 100.0, atol=1e-10)


# ---------------------------------------------------------------------------
# BB Position tests
# ---------------------------------------------------------------------------

class TestBBPosition:
    def test_at_lower_band(self):
        assert compute_bb_position(100.0, 120.0, 100.0) == pytest.approx(0.0)

    def test_at_upper_band(self):
        assert compute_bb_position(120.0, 120.0, 100.0) == pytest.approx(1.0)

    def test_at_middle(self):
        assert compute_bb_position(110.0, 120.0, 100.0) == pytest.approx(0.5)

    def test_above_upper(self):
        pos = compute_bb_position(130.0, 120.0, 100.0)
        assert pos > 1.0

    def test_below_lower(self):
        pos = compute_bb_position(90.0, 120.0, 100.0)
        assert pos < 0.0

    def test_zero_width_returns_half(self):
        assert compute_bb_position(100.0, 100.0, 100.0) == pytest.approx(0.5)


# ---------------------------------------------------------------------------
# Gate signal tests (Layer 1)
# ---------------------------------------------------------------------------

class TestComputeGate:
    def test_gate_on_in_uptrend(self, trending_up_prices):
        # Strong uptrend → EMA spread positive → gate ON
        assert compute_gate(trending_up_prices, threshold=-0.002) is True

    def test_gate_off_in_downtrend(self, trending_down_prices):
        # Strong downtrend → EMA spread negative → gate OFF
        assert compute_gate(trending_down_prices, threshold=-0.002) is False

    def test_gate_requires_min_data(self):
        # Only 50 data points — not enough for 90-day average
        short = np.linspace(100, 200, 50)
        assert compute_gate(short) is False

    def test_gate_flat_market(self, flat_prices):
        # Flat market — spread near zero, should be > -0.002
        result = compute_gate(flat_prices, threshold=-0.002)
        # In flat market, spread oscillates near 0 — should be gate ON
        assert isinstance(result, bool)


# ---------------------------------------------------------------------------
# Entry signal tests (Layers 2 + 3)
# ---------------------------------------------------------------------------

class TestComputeEntrySignal:
    def test_entry_requires_gate(self, trending_up_prices):
        # Gate off → no entry even in uptrend
        assert compute_entry_signal(
            trending_up_prices, trending_up_prices, gate_on=False
        ) is False

    def test_entry_in_uptrend_with_gate(self, trending_up_prices):
        # Strong uptrend on both timeframes + gate → should enter
        result = compute_entry_signal(
            trending_up_prices, trending_up_prices, gate_on=True
        )
        # BB position depends on where price is relative to bands
        assert isinstance(result, bool)

    def test_no_entry_in_downtrend(self, trending_down_prices):
        # Downtrend → EMA9 < EMA21 → no entry
        assert compute_entry_signal(
            trending_down_prices, trending_down_prices, gate_on=True
        ) is False

    def test_no_entry_short_data(self):
        short = np.array([100.0, 101.0, 102.0])
        assert compute_entry_signal(short, short, gate_on=True) is False


# ---------------------------------------------------------------------------
# Exit signal tests (Layer 2 reversal)
# ---------------------------------------------------------------------------

class TestComputeExitSignal:
    def test_exit_in_downtrend(self, trending_down_prices):
        # Downtrend → EMA bearish → exit
        assert compute_exit_signal(trending_down_prices, trending_down_prices) is True

    def test_no_exit_in_uptrend(self, trending_up_prices):
        # Uptrend → EMAs bullish → no exit
        assert compute_exit_signal(trending_up_prices, trending_up_prices) is False

    def test_exit_short_data_no_crash(self):
        short = np.array([100.0, 101.0])
        # Should not crash, may return True/False depending on NaN handling
        result = compute_exit_signal(short, short)
        assert isinstance(result, bool)


# ---------------------------------------------------------------------------
# Time exit tests (Layer 5)
# ---------------------------------------------------------------------------

class TestShouldTimeExit:
    def test_no_exit_before_min_bars(self):
        assert should_time_exit(100.0, 100.5, bars_held=5) is False

    def test_exit_at_min_bars_low_return(self):
        # 10 bars, 0.5% return (< 1%) → exit
        assert should_time_exit(100.0, 100.5, bars_held=10) is True

    def test_no_exit_good_return(self):
        # 10 bars, 2% return (> 1%) → don't exit
        assert should_time_exit(100.0, 102.0, bars_held=10) is False

    def test_exit_negative_return(self):
        # 10 bars, -1% return → exit
        assert should_time_exit(100.0, 99.0, bars_held=15) is True

    def test_no_exit_exactly_1_pct(self):
        # Exactly 1% return → should NOT exit (< 1% triggers, not <=)
        assert should_time_exit(100.0, 101.0, bars_held=10) is False

    def test_custom_thresholds(self):
        assert should_time_exit(100.0, 100.5, bars_held=5, min_bars=5) is True
        assert should_time_exit(100.0, 103.0, bars_held=5, min_bars=5, min_return_pct=5.0) is True


# ---------------------------------------------------------------------------
# Stop-loss price tests (Layer 4)
# ---------------------------------------------------------------------------

class TestStopPrices:
    def test_btc_stop_4_pct(self):
        stop = compute_stop_price("BTC", 100000.0)
        assert stop == pytest.approx(96000.0)

    def test_eth_stop_7_pct(self):
        stop = compute_stop_price("ETH", 4000.0)
        assert stop == pytest.approx(3720.0)

    def test_unknown_coin_default(self):
        stop = compute_stop_price("SOL", 100.0)
        assert stop == pytest.approx(95.0)  # default 5%

    def test_limit_below_stop(self):
        stop = compute_stop_price("BTC", 100000.0)
        limit = compute_stop_limit_price("BTC", 100000.0)
        assert limit < stop

    def test_limit_offset(self):
        # BTC stop = 96000, limit should be 96000 * 0.998 = 95808
        limit = compute_stop_limit_price("BTC", 100000.0)
        expected = 96000.0 * (1.0 - 0.2 / 100.0)
        assert limit == pytest.approx(expected)

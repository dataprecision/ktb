"""Tests for MomentumStrategy."""

from datetime import datetime

import numpy as np
import pytest

from ktb.exchange.interface import OrderSide
from ktb.indicators.engine import IndicatorResult
from ktb.strategies.momentum import MomentumStrategy


def make_indicators(n, **overrides):
    """Helper to create IndicatorResult with customizable values."""
    defaults = {
        "ema_9": np.full(n, 50000.0),
        "ema_21": np.full(n, 49800.0),
        "ema_200": np.full(n, 48000.0),
        "adx": np.full(n, 30.0),
        "plus_di": np.full(n, 25.0),
        "minus_di": np.full(n, 15.0),
        "rsi": np.full(n, 50.0),
        "atr": np.full(n, 1000.0),
        "bb_upper": np.full(n, 52000.0),
        "bb_middle": np.full(n, 50000.0),
        "bb_lower": np.full(n, 48000.0),
        "bb_width": np.full(n, 0.08),
        "sma_volume_20": np.full(n, 500.0),
        "sma_atr_20": np.full(n, 900.0),
    }
    defaults.update(overrides)
    return IndicatorResult(**defaults)


@pytest.fixture
def momentum():
    strat = MomentumStrategy(symbol="SOL/USDT", capital=400.0)
    strat.activate()
    return strat


class TestMomentumEntry:
    def test_long_entry_on_bullish_cross(self, momentum):
        """EMA9 crosses above EMA21, price > EMA200, RSI in range, volume OK."""
        indicators = make_indicators(
            3,
            ema_9=np.array([49700.0, 49800.0, 50200.0]),    # Crosses above
            ema_21=np.array([49900.0, 49900.0, 50000.0]),   # EMA21
            ema_200=np.array([48000.0, 48000.0, 48000.0]),
            rsi=np.array([50.0, 50.0, 55.0]),
            atr=np.array([1000.0, 1000.0, 1000.0]),
            sma_volume_20=np.array([500.0, 500.0, 500.0]),
        )
        ts = datetime(2025, 7, 1)
        # idx=2: prev EMA9 (49800) <= prev EMA21 (49900), curr EMA9 (50200) > curr EMA21 (50000)
        orders = momentum.on_candle(2, ts, 50100, 50500, 50000, 50200, 600, indicators)
        assert len(orders) == 1
        assert orders[0].side == OrderSide.BUY
        assert momentum.in_position
        assert momentum.position_side == "long"

    def test_short_entry_on_bearish_cross(self, momentum):
        """EMA9 crosses below EMA21, price < EMA200, RSI in range, volume OK."""
        indicators = make_indicators(
            3,
            ema_9=np.array([50200.0, 50100.0, 49700.0]),    # Crosses below
            ema_21=np.array([50000.0, 50000.0, 49900.0]),
            ema_200=np.array([51000.0, 51000.0, 51000.0]),   # Price below EMA200
            rsi=np.array([50.0, 50.0, 45.0]),
            atr=np.array([1000.0, 1000.0, 1000.0]),
            sma_volume_20=np.array([500.0, 500.0, 500.0]),
        )
        ts = datetime(2025, 7, 1)
        orders = momentum.on_candle(2, ts, 49800, 50000, 49500, 49700, 600, indicators)
        assert len(orders) == 1
        assert orders[0].side == OrderSide.SELL
        assert momentum.position_side == "short"

    def test_no_entry_when_rsi_extreme(self, momentum):
        """RSI above 70 blocks entry."""
        indicators = make_indicators(
            3,
            ema_9=np.array([49700.0, 49800.0, 50200.0]),
            ema_21=np.array([49900.0, 49900.0, 50000.0]),
            ema_200=np.array([48000.0, 48000.0, 48000.0]),
            rsi=np.array([50.0, 50.0, 75.0]),  # Too high
            atr=np.array([1000.0, 1000.0, 1000.0]),
            sma_volume_20=np.array([500.0, 500.0, 500.0]),
        )
        ts = datetime(2025, 7, 1)
        orders = momentum.on_candle(2, ts, 50100, 50500, 50000, 50200, 600, indicators)
        assert len(orders) == 0

    def test_no_entry_when_volume_low(self, momentum):
        """Low volume blocks entry."""
        indicators = make_indicators(
            3,
            ema_9=np.array([49700.0, 49800.0, 50200.0]),
            ema_21=np.array([49900.0, 49900.0, 50000.0]),
            ema_200=np.array([48000.0, 48000.0, 48000.0]),
            rsi=np.array([50.0, 50.0, 55.0]),
            atr=np.array([1000.0, 1000.0, 1000.0]),
            sma_volume_20=np.array([500.0, 500.0, 500.0]),
        )
        ts = datetime(2025, 7, 1)
        # Volume 300 < SMA 500
        orders = momentum.on_candle(2, ts, 50100, 50500, 50000, 50200, 300, indicators)
        assert len(orders) == 0

    def test_no_entry_when_inactive(self, momentum):
        momentum.deactivate()
        indicators = make_indicators(3)
        ts = datetime(2025, 7, 1)
        orders = momentum.on_candle(2, ts, 50100, 50500, 50000, 50200, 600, indicators)
        assert len(orders) == 0


class TestMomentumStopLoss:
    def test_long_stop_loss_exit(self, momentum):
        """Long position exits when low hits stop loss."""
        # Setup: enter long
        entry_indicators = make_indicators(
            3,
            ema_9=np.array([49700.0, 49800.0, 50200.0]),
            ema_21=np.array([49900.0, 49900.0, 50000.0]),
            ema_200=np.array([48000.0, 48000.0, 48000.0]),
            rsi=np.array([50.0, 50.0, 55.0]),
            atr=np.array([1000.0, 1000.0, 1000.0]),
            sma_volume_20=np.array([500.0, 500.0, 500.0]),
        )
        momentum.on_candle(2, datetime(2025, 7, 1), 50100, 50500, 50000, 50200, 600, entry_indicators)
        assert momentum.in_position
        stop = momentum.stop_loss  # Should be entry - 1.5*ATR = 50200 - 1500 = 48700

        # Create candle that hits stop
        exit_indicators = make_indicators(
            4,
            ema_9=np.array([49700.0, 49800.0, 50200.0, 50100.0]),
            ema_21=np.array([49900.0, 49900.0, 50000.0, 50050.0]),
            atr=np.array([1000.0, 1000.0, 1000.0, 1000.0]),
        )
        orders = momentum.on_candle(3, datetime(2025, 7, 1, 4), 49000, 49200, 48500, 48800, 600, exit_indicators)
        assert len(orders) == 1
        assert orders[0].side == OrderSide.SELL
        assert not momentum.in_position


class TestMomentumEMACrossExit:
    def test_long_exits_on_bearish_ema_cross(self, momentum):
        """Long exits when EMA9 < EMA21."""
        # Enter long manually
        momentum.in_position = True
        momentum.position_side = "long"
        momentum.entry_price = 50000
        momentum.stop_loss = 48500
        momentum.highest_since_entry = 50500
        momentum.position_amount = 0.1

        indicators = make_indicators(
            3,
            ema_9=np.array([50200.0, 50100.0, 49800.0]),  # Now below EMA21
            ema_21=np.array([50000.0, 50000.0, 50000.0]),
            atr=np.array([1000.0, 1000.0, 1000.0]),
        )
        orders = momentum.on_candle(2, datetime(2025, 7, 2), 50100, 50200, 49900, 50000, 600, indicators)
        assert len(orders) == 1
        assert orders[0].side == OrderSide.SELL
        assert not momentum.in_position


class TestMomentumPositionSizing:
    def test_position_size_respects_risk_limit(self, momentum):
        """Position size = (capital * risk_pct) / (stop_distance / price)."""
        indicators = make_indicators(
            3,
            ema_9=np.array([49700.0, 49800.0, 50200.0]),
            ema_21=np.array([49900.0, 49900.0, 50000.0]),
            ema_200=np.array([48000.0, 48000.0, 48000.0]),
            rsi=np.array([50.0, 50.0, 55.0]),
            atr=np.array([1000.0, 1000.0, 1000.0]),
            sma_volume_20=np.array([500.0, 500.0, 500.0]),
        )
        orders = momentum.on_candle(2, datetime(2025, 7, 1), 50100, 50500, 50000, 50200, 600, indicators)
        assert len(orders) == 1
        # Max leverage check: position_value <= capital * max_leverage
        position_value = orders[0].amount * 50200
        assert position_value <= 400.0 * 3 + 1  # Allow rounding

"""Tests for GridStrategy."""

from datetime import datetime

import numpy as np
import pytest

from ktb.exchange.interface import Fill, OrderSide
from ktb.indicators.engine import IndicatorResult
from ktb.strategies.grid import GridStrategy


@pytest.fixture
def grid():
    return GridStrategy(symbol="BTC/USDT", capital=2200.0, num_levels=10)


@pytest.fixture
def dummy_indicators():
    """Create dummy indicators for grid (grid doesn't use them directly)."""
    n = 1
    return IndicatorResult(
        ema_9=np.array([50000.0]),
        ema_21=np.array([50000.0]),
        ema_200=np.array([50000.0]),
        adx=np.array([15.0]),
        plus_di=np.array([20.0]),
        minus_di=np.array([20.0]),
        rsi=np.array([50.0]),
        atr=np.array([1000.0]),
        bb_upper=np.array([51000.0]),
        bb_middle=np.array([50000.0]),
        bb_lower=np.array([49000.0]),
        bb_width=np.array([0.04]),
        sma_volume_20=np.array([100.0]),
        sma_atr_20=np.array([1000.0]),
    )


class TestGridCalibration:
    def test_initial_calibration_creates_orders(self, grid, dummy_indicators):
        grid.activate()
        ts = datetime(2025, 7, 1)
        orders = grid.on_candle(0, ts, 50000, 51000, 49000, 50000, 100, dummy_indicators)
        assert len(orders) > 0
        assert grid.center_price == 50000
        assert grid.last_calibration == ts

    def test_grid_levels_span_range(self, grid, dummy_indicators):
        grid.activate()
        ts = datetime(2025, 7, 1)
        grid.on_candle(0, ts, 50000, 51000, 49000, 50000, 100, dummy_indicators)
        assert len(grid.grid_levels) == 10
        assert grid.grid_levels[0] == pytest.approx(45000, rel=0.01)
        assert grid.grid_levels[-1] == pytest.approx(55000, rel=0.01)

    def test_buy_orders_placed_below_price(self, grid, dummy_indicators):
        grid.activate()
        ts = datetime(2025, 7, 1)
        orders = grid.on_candle(0, ts, 50000, 51000, 49000, 50000, 100, dummy_indicators)
        buy_orders = [o for o in orders if o.side == OrderSide.BUY]
        for o in buy_orders:
            assert o.price < 50000 * 0.998

    def test_stop_loss_placed(self, grid, dummy_indicators):
        grid.activate()
        ts = datetime(2025, 7, 1)
        orders = grid.on_candle(0, ts, 50000, 51000, 49000, 50000, 100, dummy_indicators)
        stop_orders = [o for o in orders if o.stop_price is not None]
        assert len(stop_orders) == 1
        # Stop should be 15% below grid bottom
        grid_bottom = 45000
        expected_stop = grid_bottom * (1 - 0.15)
        assert stop_orders[0].stop_price == pytest.approx(expected_stop, rel=0.01)


class TestGridInactive:
    def test_no_orders_when_inactive(self, grid, dummy_indicators):
        ts = datetime(2025, 7, 1)
        orders = grid.on_candle(0, ts, 50000, 51000, 49000, 50000, 100, dummy_indicators)
        assert len(orders) == 0


class TestGridRecalibration:
    def test_recalibration_on_price_shift(self, grid, dummy_indicators):
        grid.activate()
        ts1 = datetime(2025, 7, 1)
        grid.on_candle(0, ts1, 50000, 51000, 49000, 50000, 100, dummy_indicators)

        # Shift price >5% from center
        ts2 = datetime(2025, 7, 1, 4)
        orders = grid.on_candle(1, ts2, 54000, 55000, 53000, 54000, 100, dummy_indicators)
        assert len(orders) > 0  # Recalibration triggered
        assert grid.center_price == 54000


class TestGridOnFill:
    def test_buy_fill_tracked(self, grid):
        fill = Fill(
            order_id="sim_1", symbol="BTC/USDT", side=OrderSide.BUY,
            amount=0.01, price=49000, fee=0.98, timestamp=datetime(2025, 7, 1),
            strategy="grid",
        )
        grid.on_fill(fill)
        assert 49000 in grid._filled_buys

    def test_other_strategy_fill_ignored(self, grid):
        fill = Fill(
            order_id="sim_1", symbol="BTC/USDT", side=OrderSide.BUY,
            amount=0.01, price=49000, fee=0.98, timestamp=datetime(2025, 7, 1),
            strategy="momentum",
        )
        grid.on_fill(fill)
        assert len(grid._filled_buys) == 0

"""Tests for SimulatedExchange."""

from datetime import datetime

import pytest

from ktb.backtesting.simulated_exchange import SimulatedExchange
from ktb.exchange.interface import Order, OrderSide, OrderType, PositionSide


@pytest.fixture
def exchange():
    return SimulatedExchange(initial_capital=10000.0)


@pytest.fixture
def ts():
    return datetime(2025, 7, 1, 12, 0, 0)


class TestMarketOrders:
    def test_market_buy_fills_at_open(self, exchange, ts):
        order = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.MARKET, amount=0.1, strategy="test", timestamp=ts,
        )
        exchange.place_order(order)
        fills = exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)
        assert len(fills) == 1
        assert fills[0].price == 50000  # Fills at open
        assert fills[0].fee > 0

    def test_market_sell_fills_at_open(self, exchange, ts):
        # First buy to create position
        buy = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.MARKET, amount=0.1, strategy="test", timestamp=ts,
        )
        exchange.place_order(buy)
        exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)

        # Now sell
        sell = Order(
            id="", symbol="BTC/USDT", side=OrderSide.SELL,
            type=OrderType.MARKET, amount=0.1, strategy="test", timestamp=ts,
        )
        exchange.place_order(sell)
        fills = exchange.process_candle("BTC/USDT", ts, 51000, 52000, 50000, 51500)
        assert len(fills) == 1
        assert fills[0].price == 51000
        assert fills[0].pnl > 0  # Profit from 50000 -> 51000


class TestLimitOrders:
    def test_limit_buy_fills_when_low_below_price(self, exchange, ts):
        order = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.LIMIT, amount=0.1, price=49500,
            strategy="test", timestamp=ts,
        )
        exchange.place_order(order)
        # Candle low touches limit price
        fills = exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)
        assert len(fills) == 1
        assert fills[0].price == 49500

    def test_limit_buy_no_fill_when_low_above_price(self, exchange, ts):
        order = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.LIMIT, amount=0.1, price=48000,
            strategy="test", timestamp=ts,
        )
        exchange.place_order(order)
        # Candle low does NOT touch limit price
        fills = exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)
        assert len(fills) == 0

    def test_limit_sell_fills_when_high_above_price(self, exchange, ts):
        # Create a long position first
        buy = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.MARKET, amount=0.1, strategy="test", timestamp=ts,
        )
        exchange.place_order(buy)
        exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50000)

        sell = Order(
            id="", symbol="BTC/USDT", side=OrderSide.SELL,
            type=OrderType.LIMIT, amount=0.1, price=51500,
            strategy="test", timestamp=ts,
        )
        exchange.place_order(sell)
        fills = exchange.process_candle("BTC/USDT", ts, 50500, 52000, 50000, 51000)
        assert len(fills) == 1
        assert fills[0].price == 51500

    def test_limit_sell_no_fill_when_high_below_price(self, exchange, ts):
        sell = Order(
            id="", symbol="BTC/USDT", side=OrderSide.SELL,
            type=OrderType.LIMIT, amount=0.1, price=55000,
            strategy="test", timestamp=ts,
        )
        exchange.place_order(sell)
        fills = exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)
        assert len(fills) == 0


class TestStopOrders:
    def test_stop_sell_triggers_on_low(self, exchange, ts):
        # Create position
        buy = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.MARKET, amount=0.1, strategy="test", timestamp=ts,
        )
        exchange.place_order(buy)
        exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50000)

        stop = Order(
            id="", symbol="BTC/USDT", side=OrderSide.SELL,
            type=OrderType.STOP, amount=0.1, stop_price=48000,
            strategy="test", timestamp=ts,
        )
        exchange.place_order(stop)
        fills = exchange.process_candle("BTC/USDT", ts, 49000, 49500, 47500, 48000)
        assert len(fills) == 1
        assert fills[0].price == 48000

    def test_stop_sell_no_trigger_when_low_above_stop(self, exchange, ts):
        stop = Order(
            id="", symbol="BTC/USDT", side=OrderSide.SELL,
            type=OrderType.STOP, amount=0.1, stop_price=48000,
            strategy="test", timestamp=ts,
        )
        exchange.place_order(stop)
        fills = exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)
        assert len(fills) == 0


class TestFees:
    def test_taker_fee_applied_to_market_orders(self, exchange, ts):
        order = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.MARKET, amount=1.0, strategy="test", timestamp=ts,
        )
        exchange.place_order(order)
        fills = exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)
        expected_fee = 1.0 * 50000 * 0.0004
        assert abs(fills[0].fee - expected_fee) < 0.01

    def test_maker_fee_applied_to_limit_orders(self, exchange, ts):
        order = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.LIMIT, amount=0.1, price=49000,
            strategy="test", timestamp=ts,
        )
        exchange.place_order(order)
        fills = exchange.process_candle("BTC/USDT", ts, 50000, 51000, 48000, 50500)
        expected_fee = 0.1 * 49000 * 0.0002
        assert abs(fills[0].fee - expected_fee) < 0.01


class TestPositionTracking:
    def test_long_position_created(self, exchange, ts):
        order = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.MARKET, amount=0.5, strategy="test", timestamp=ts,
        )
        exchange.place_order(order)
        exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)
        pos = exchange.get_position("BTC/USDT")
        assert pos is not None
        assert pos.side == PositionSide.LONG
        assert pos.amount == 0.5
        assert pos.entry_price == 50000

    def test_position_closed_after_sell(self, exchange, ts):
        buy = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.MARKET, amount=0.5, strategy="test", timestamp=ts,
        )
        exchange.place_order(buy)
        exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)

        sell = Order(
            id="", symbol="BTC/USDT", side=OrderSide.SELL,
            type=OrderType.MARKET, amount=0.5, strategy="test", timestamp=ts,
        )
        exchange.place_order(sell)
        exchange.process_candle("BTC/USDT", ts, 51000, 52000, 50000, 51500)

        pos = exchange.get_position("BTC/USDT")
        assert pos is None


class TestEquity:
    def test_equity_includes_unrealized_pnl(self, exchange, ts):
        order = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.MARKET, amount=1.0, strategy="test", timestamp=ts,
        )
        exchange.place_order(order)
        exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)
        equity = exchange.get_equity({"BTC/USDT": 52000})
        # Should be initial - fee + unrealized gain
        expected_gain = (52000 - 50000) * 1.0
        fee = 1.0 * 50000 * 0.0004
        expected = 10000 - fee + expected_gain
        assert abs(equity - expected) < 1.0

    def test_funding_payment_short(self, exchange, ts):
        # Open short position
        sell = Order(
            id="", symbol="BTC/USDT", side=OrderSide.SELL,
            type=OrderType.MARKET, amount=1.0, strategy="test", timestamp=ts,
        )
        exchange.place_order(sell)
        exchange.process_candle("BTC/USDT", ts, 50000, 51000, 49000, 50500)

        initial_balance = exchange.balance.total
        payment = exchange.apply_funding_payment("BTC/USDT", 0.0001)
        # Short receives positive funding
        assert payment > 0
        assert exchange.balance.total > initial_balance


class TestCancelOrder:
    def test_cancel_releases_locked_funds(self, exchange, ts):
        # Use a price that is within available balance (cost = 0.1 * 49000 = 4900)
        order = Order(
            id="", symbol="BTC/USDT", side=OrderSide.BUY,
            type=OrderType.LIMIT, amount=0.1, price=49000,
            strategy="test", timestamp=ts,
        )
        placed = exchange.place_order(order)
        assert exchange.balance.locked == pytest.approx(4900.0)
        exchange.cancel_order(placed.id)
        assert exchange.balance.locked == 0
        assert exchange.balance.available == 10000.0

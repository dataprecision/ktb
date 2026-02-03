"""Tests for FundingArbStrategy."""

from datetime import datetime

import pytest

from ktb.exchange.interface import OrderSide
from ktb.strategies.funding_arb import FundingArbStrategy


@pytest.fixture
def arb():
    return FundingArbStrategy(symbol="BTC/USDT", capital=300.0)


class TestFundingArbEntry:
    def test_enters_when_rate_above_threshold(self, arb):
        ts = datetime(2025, 7, 1)
        orders = arb.check_funding_rate(0.0002, 50000, ts)  # 0.02% > 0.005%
        # Delta-neutral: spot buy + perp short
        assert len(orders) == 2
        assert orders[0].side == OrderSide.BUY
        assert orders[0].symbol == "BTC/USDT"
        assert orders[1].side == OrderSide.SELL
        assert orders[1].symbol == "BTC/USDT:USDT"
        assert arb.in_position

    def test_no_entry_when_rate_below_threshold(self, arb):
        ts = datetime(2025, 7, 1)
        orders = arb.check_funding_rate(0.00003, 50000, ts)  # 0.003% < 0.005%
        assert len(orders) == 0
        assert not arb.in_position

    def test_position_amount_calculated(self, arb):
        ts = datetime(2025, 7, 1)
        orders = arb.check_funding_rate(0.0002, 50000, ts)
        # half_capital = 150, amount = 150/50000 = 0.003
        assert arb.position_amount == pytest.approx(0.003)


class TestFundingArbExit:
    def test_exits_after_consecutive_negative_rates(self, arb):
        ts = datetime(2025, 7, 1)
        # Enter
        arb.check_funding_rate(0.0002, 50000, ts)
        assert arb.in_position

        # 3 consecutive negative rates
        arb.check_funding_rate(-0.0001, 50000, ts)
        assert arb.in_position
        arb.check_funding_rate(-0.0001, 50000, ts)
        assert arb.in_position
        orders = arb.check_funding_rate(-0.0001, 50000, ts)
        # Delta-neutral exit: sell spot + buy perp
        assert len(orders) == 2
        assert orders[0].side == OrderSide.SELL
        assert orders[0].symbol == "BTC/USDT"
        assert orders[1].side == OrderSide.BUY
        assert orders[1].symbol == "BTC/USDT:USDT"
        assert not arb.in_position

    def test_negative_count_resets_on_positive_rate(self, arb):
        ts = datetime(2025, 7, 1)
        arb.check_funding_rate(0.0002, 50000, ts)

        arb.check_funding_rate(-0.0001, 50000, ts)
        arb.check_funding_rate(-0.0001, 50000, ts)
        # Positive rate resets counter
        arb.check_funding_rate(0.0001, 50000, ts)
        assert arb.negative_rate_count == 0
        assert arb.in_position

    def test_funding_collected_on_positive_rates(self, arb):
        ts = datetime(2025, 7, 1)
        arb.check_funding_rate(0.0002, 50000, ts)
        arb.check_funding_rate(0.0001, 50000, ts)
        assert arb.total_funding_collected > 0

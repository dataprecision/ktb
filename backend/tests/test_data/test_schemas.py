"""Tests for data schemas."""

from datetime import datetime, timezone

from ktb.data.schemas import CandleSchema, FundingRateSchema, Timeframe


def test_timeframe_values():
    """Timeframe enum has expected values."""
    assert Timeframe.H1 == "1h"
    assert Timeframe.H4 == "4h"
    assert Timeframe.D1 == "1d"


def test_candle_schema():
    """CandleSchema validates and serializes."""
    candle = CandleSchema(
        symbol="BTC/USDT",
        timeframe=Timeframe.H4,
        timestamp=datetime(2025, 7, 1, 0, 0, tzinfo=timezone.utc),
        open=60000.0,
        high=61000.0,
        low=59500.0,
        close=60500.0,
        volume=1234.56,
    )
    assert candle.symbol == "BTC/USDT"
    assert candle.timeframe == Timeframe.H4
    assert candle.high > candle.low


def test_funding_rate_schema():
    """FundingRateSchema validates."""
    rate = FundingRateSchema(
        symbol="BTC/USDT",
        timestamp=datetime(2025, 7, 1, 0, 0, tzinfo=timezone.utc),
        funding_rate=0.0001,
        mark_price=60000.0,
    )
    assert rate.funding_rate == 0.0001
    assert rate.mark_price == 60000.0


def test_funding_rate_optional_mark():
    """mark_price is optional."""
    rate = FundingRateSchema(
        symbol="BTC/USDT",
        timestamp=datetime(2025, 7, 1, 0, 0, tzinfo=timezone.utc),
        funding_rate=0.0001,
    )
    assert rate.mark_price is None

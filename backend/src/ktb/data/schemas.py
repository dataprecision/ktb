"""Pydantic schemas for market data."""

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class Timeframe(str, Enum):
    """Supported candle timeframes."""

    M1 = "1m"
    M5 = "5m"
    M15 = "15m"
    H1 = "1h"
    H4 = "4h"
    D1 = "1d"


class CandleSchema(BaseModel):
    """OHLCV candle data."""

    symbol: str = Field(description="Trading pair, e.g. BTC/USDT")
    timeframe: Timeframe
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    model_config = {"from_attributes": True}


class FundingRateSchema(BaseModel):
    """Perpetual futures funding rate."""

    symbol: str = Field(description="Trading pair, e.g. BTC/USDT")
    timestamp: datetime
    funding_rate: float
    mark_price: float | None = None

    model_config = {"from_attributes": True}

"""Data API routes — candles and indicators."""

from datetime import datetime

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ktb.api.deps import get_db
from ktb.data.candle_store import CandleStore
from ktb.data.schemas import Timeframe

router = APIRouter(prefix="/data", tags=["data"])


class CandleResponse(BaseModel):
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: float


class IndicatorResponse(BaseModel):
    timestamp: str
    ema_9: float | None
    ema_21: float | None
    ema_200: float | None
    adx: float | None
    rsi: float | None
    atr: float | None
    bb_upper: float | None
    bb_middle: float | None
    bb_lower: float | None


@router.get("/candles", response_model=list[CandleResponse])
async def get_candles(
    symbol: str = Query("BTC/USDT"),
    timeframe: str = Query("4h"),
    start: str = Query(..., description="Start date YYYY-MM-DD"),
    end: str = Query(..., description="End date YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
):
    """Get historical candle data."""
    try:
        tf = Timeframe(timeframe)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid timeframe: {timeframe}")

    start_dt = datetime.fromisoformat(start)
    end_dt = datetime.fromisoformat(end)

    store = CandleStore(db)
    candles = await store.get_candles(symbol, tf, start_dt, end_dt)

    return [
        CandleResponse(
            timestamp=c.timestamp.isoformat(),
            open=c.open,
            high=c.high,
            low=c.low,
            close=c.close,
            volume=c.volume,
        )
        for c in candles
    ]


@router.get("/indicators", response_model=list[IndicatorResponse])
async def get_indicators(
    symbol: str = Query("BTC/USDT"),
    timeframe: str = Query("4h"),
    start: str = Query(..., description="Start date YYYY-MM-DD"),
    end: str = Query(..., description="End date YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
):
    """Get computed indicators for a date range."""
    try:
        tf = Timeframe(timeframe)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Invalid timeframe: {timeframe}")

    start_dt = datetime.fromisoformat(start)
    end_dt = datetime.fromisoformat(end)

    store = CandleStore(db)
    candles = await store.get_candles(symbol, tf, start_dt, end_dt)

    if not candles:
        return []

    from ktb.indicators.engine import IndicatorEngine

    opens = np.array([c.open for c in candles], dtype=np.float64)
    highs = np.array([c.high for c in candles], dtype=np.float64)
    lows = np.array([c.low for c in candles], dtype=np.float64)
    closes = np.array([c.close for c in candles], dtype=np.float64)
    volumes = np.array([c.volume for c in candles], dtype=np.float64)

    engine = IndicatorEngine()
    ind = engine.compute_full(opens, highs, lows, closes, volumes)

    def safe_float(v):
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return None
        return round(float(v), 4)

    return [
        IndicatorResponse(
            timestamp=candles[i].timestamp.isoformat(),
            ema_9=safe_float(ind.ema_9[i]),
            ema_21=safe_float(ind.ema_21[i]),
            ema_200=safe_float(ind.ema_200[i]),
            adx=safe_float(ind.adx[i]),
            rsi=safe_float(ind.rsi[i]),
            atr=safe_float(ind.atr[i]),
            bb_upper=safe_float(ind.bb_upper[i]),
            bb_middle=safe_float(ind.bb_middle[i]),
            bb_lower=safe_float(ind.bb_lower[i]),
        )
        for i in range(len(candles))
    ]

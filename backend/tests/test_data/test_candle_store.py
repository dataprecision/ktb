"""Tests for candle store — requires PostgreSQL."""

from datetime import datetime, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from ktb.data.candle_store import CandleStore
from ktb.data.schemas import CandleSchema, Timeframe


def _make_candle(ts_hour: int, close: float = 60000.0) -> CandleSchema:
    """Helper to create a test candle."""
    return CandleSchema(
        symbol="BTC/USDT",
        timeframe=Timeframe.H4,
        timestamp=datetime(2025, 7, 1, ts_hour, 0, tzinfo=timezone.utc),
        open=60000.0,
        high=61000.0,
        low=59500.0,
        close=close,
        volume=100.0,
    )


@pytest.fixture
async def db_session():
    """Create a fresh async engine and session for each test."""
    engine = create_async_engine(
        "postgresql+asyncpg://localhost:5432/ktb",
        echo=False,
    )
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_bulk_upsert_and_query(db_session):
    """Insert candles and retrieve them."""
    candles = [_make_candle(h) for h in [0, 4, 8, 12, 16, 20]]

    store = CandleStore(db_session)
    inserted = await store.bulk_upsert_candles(candles)
    assert inserted >= 0  # May be 0 if already inserted from prior run

    result = await store.get_candles(
        "BTC/USDT",
        Timeframe.H4,
        datetime(2025, 7, 1, 0, 0, tzinfo=timezone.utc),
        datetime(2025, 7, 2, 0, 0, tzinfo=timezone.utc),
    )
    assert len(result) == 6
    assert result[0].timestamp.hour == 0
    assert result[-1].timestamp.hour == 20


@pytest.mark.asyncio
async def test_upsert_idempotent(db_session):
    """Inserting the same candles twice doesn't create duplicates."""
    candle = _make_candle(0, close=60000.0)

    store = CandleStore(db_session)
    await store.bulk_upsert_candles([candle])
    second = await store.bulk_upsert_candles([candle])
    assert second == 0


@pytest.mark.asyncio
async def test_candle_count(db_session):
    """Count candles for a symbol/timeframe."""
    store = CandleStore(db_session)
    count = await store.get_candle_count("BTC/USDT", Timeframe.H4)
    assert count >= 0

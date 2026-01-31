"""Async PostgreSQL storage for candle and funding rate data."""

from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ktb.data.schemas import CandleSchema, FundingRateSchema, Timeframe
from ktb.models.candle import Candle, FundingRate


class CandleStore:
    """Async PostgreSQL operations for candle data."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def bulk_upsert_candles(
        self, candles: list[CandleSchema], batch_size: int = 500
    ) -> int:
        """Insert candles, skip duplicates on conflict.

        Uses PostgreSQL ON CONFLICT DO NOTHING for idempotent inserts.
        Batches inserts to avoid exceeding asyncpg parameter limits.
        Returns the number of rows inserted.
        """
        if not candles:
            return 0

        total_inserted = 0
        for i in range(0, len(candles), batch_size):
            batch = candles[i : i + batch_size]
            values = [
                {
                    "symbol": c.symbol,
                    "timeframe": c.timeframe.value,
                    "timestamp": c.timestamp,
                    "open": c.open,
                    "high": c.high,
                    "low": c.low,
                    "close": c.close,
                    "volume": c.volume,
                }
                for c in batch
            ]

            stmt = pg_insert(Candle).values(values)
            stmt = stmt.on_conflict_do_nothing(
                constraint="uq_candle_symbol_tf_ts",
            )
            result = await self.session.execute(stmt)
            total_inserted += result.rowcount  # type: ignore[assignment]

        await self.session.commit()
        return total_inserted

    async def get_candles(
        self,
        symbol: str,
        timeframe: Timeframe,
        start: datetime,
        end: datetime,
    ) -> list[CandleSchema]:
        """Retrieve candles for a symbol/timeframe within a date range."""
        stmt = (
            select(Candle)
            .where(
                Candle.symbol == symbol,
                Candle.timeframe == timeframe.value,
                Candle.timestamp >= start,
                Candle.timestamp < end,
            )
            .order_by(Candle.timestamp)
        )
        result = await self.session.execute(stmt)
        rows = result.scalars().all()

        return [
            CandleSchema(
                symbol=row.symbol,
                timeframe=Timeframe(row.timeframe),
                timestamp=row.timestamp,
                open=row.open,
                high=row.high,
                low=row.low,
                close=row.close,
                volume=row.volume,
            )
            for row in rows
        ]

    async def get_candle_count(self, symbol: str, timeframe: Timeframe) -> int:
        """Count candles for a symbol/timeframe."""
        result = await self.session.execute(
            text(
                "SELECT COUNT(*) FROM candles WHERE symbol = :symbol AND timeframe = :tf"
            ),
            {"symbol": symbol, "tf": timeframe.value},
        )
        return result.scalar_one()

    async def bulk_upsert_funding_rates(self, rates: list[FundingRateSchema]) -> int:
        """Insert funding rates, skip duplicates."""
        if not rates:
            return 0

        values = [
            {
                "symbol": r.symbol,
                "timestamp": r.timestamp,
                "funding_rate": r.funding_rate,
                "mark_price": r.mark_price,
            }
            for r in rates
        ]

        stmt = pg_insert(FundingRate).values(values)
        stmt = stmt.on_conflict_do_nothing(
            constraint="uq_funding_symbol_ts",
        )
        result = await self.session.execute(stmt)
        await self.session.commit()
        return result.rowcount  # type: ignore[return-value]

    async def get_funding_rates(
        self,
        symbol: str,
        start: datetime,
        end: datetime,
    ) -> list[FundingRateSchema]:
        """Retrieve funding rates for a symbol within a date range."""
        stmt = (
            select(FundingRate)
            .where(
                FundingRate.symbol == symbol,
                FundingRate.timestamp >= start,
                FundingRate.timestamp < end,
            )
            .order_by(FundingRate.timestamp)
        )
        result = await self.session.execute(stmt)
        rows = result.scalars().all()

        return [
            FundingRateSchema(
                symbol=row.symbol,
                timestamp=row.timestamp,
                funding_rate=row.funding_rate,
                mark_price=row.mark_price,
            )
            for row in rows
        ]

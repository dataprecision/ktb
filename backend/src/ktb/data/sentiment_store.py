"""Async PostgreSQL storage for sentiment index data."""

from __future__ import annotations

import json
import urllib.request
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ktb.models.sentiment import SentimentIndex

SOURCE_FEAR_GREED = "fear_greed"


class SentimentStore:
    """Async PostgreSQL operations for sentiment index data."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_fear_greed(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> dict[str, int]:
        """Get Fear & Greed values from DB, fetching from API if needed.

        Returns dict of {YYYY-MM-DD: value}.
        Only fetches new data from API if DB is missing recent entries.
        """
        # Check what we have in DB
        latest_stmt = (
            select(func.max(SentimentIndex.date))
            .where(SentimentIndex.source == SOURCE_FEAR_GREED)
        )
        result = await self.session.execute(latest_stmt)
        latest_date = result.scalar()

        today = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0,
        )

        # Fetch from API if DB is empty or stale (missing yesterday's data)
        yesterday = today - timedelta(days=1)
        if latest_date is None or latest_date.date() < yesterday.date():
            await self._sync_fear_greed_from_api()

        # Query from DB
        stmt = (
            select(SentimentIndex)
            .where(SentimentIndex.source == SOURCE_FEAR_GREED)
        )
        if start:
            stmt = stmt.where(SentimentIndex.date >= start)
        if end:
            stmt = stmt.where(SentimentIndex.date <= end)
        stmt = stmt.order_by(SentimentIndex.date)

        result = await self.session.execute(stmt)
        rows = result.scalars().all()

        return {
            row.date.strftime("%Y-%m-%d"): int(row.value)
            for row in rows
        }

    async def _sync_fear_greed_from_api(self) -> int:
        """Fetch Fear & Greed Index from alternative.me and upsert into DB.

        Returns number of new rows inserted.
        """
        url = "https://api.alternative.me/fng/?limit=3000&format=json"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        resp = urllib.request.urlopen(req, timeout=30)
        data = json.loads(resp.read())

        entries = data.get("data", [])
        if not entries:
            return 0

        values = []
        for entry in entries:
            ts = int(entry["timestamp"])
            dt = datetime.fromtimestamp(ts, tz=timezone.utc)
            values.append({
                "source": SOURCE_FEAR_GREED,
                "date": dt,
                "value": float(entry["value"]),
                "label": entry.get("value_classification"),
            })

        # Batch upsert
        total_inserted = 0
        batch_size = 500
        for i in range(0, len(values), batch_size):
            batch = values[i:i + batch_size]
            stmt = pg_insert(SentimentIndex).values(batch)
            stmt = stmt.on_conflict_do_nothing(
                constraint="uq_sentiment_source_date",
            )
            result = await self.session.execute(stmt)
            total_inserted += result.rowcount

        await self.session.commit()
        return total_inserted

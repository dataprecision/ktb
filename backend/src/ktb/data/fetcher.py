"""Binance data fetcher using CCXT."""

import asyncio
from datetime import datetime, timedelta, timezone

import ccxt.async_support as ccxt_async
import structlog

from ktb.data.schemas import CandleSchema, FundingRateSchema, Timeframe

logger = structlog.get_logger()


class BinanceDataFetcher:
    """Fetch historical OHLCV and funding rate data from Binance."""

    def __init__(self, testnet: bool = False):
        self.exchange = ccxt_async.binance(
            {
                "enableRateLimit": True,
                "options": {"defaultType": "spot"},
            }
        )
        if testnet:
            self.exchange.set_sandbox_mode(True)

    async def close(self):
        await self.exchange.close()

    async def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: Timeframe,
        since: datetime,
        until: datetime,
        limit_per_request: int = 1000,
        sleep_ms: int = 100,
    ) -> list[CandleSchema]:
        """Fetch OHLCV candles with pagination.

        Paginates using the `since` parameter, fetching up to `limit_per_request`
        candles per API call with `sleep_ms` delay between requests.
        """
        all_candles: list[CandleSchema] = []
        since_ms = int(since.timestamp() * 1000)
        until_ms = int(until.timestamp() * 1000)

        logger.info(
            "fetch_ohlcv.start",
            symbol=symbol,
            timeframe=timeframe.value,
            since=since.isoformat(),
            until=until.isoformat(),
        )

        while since_ms < until_ms:
            raw = await self.exchange.fetch_ohlcv(
                symbol,
                timeframe=timeframe.value,
                since=since_ms,
                limit=limit_per_request,
            )

            if not raw:
                break

            for row in raw:
                ts_ms, o, h, l, c, v = row
                ts = datetime.fromtimestamp(ts_ms / 1000, tz=timezone.utc)
                if ts >= until:
                    break
                all_candles.append(
                    CandleSchema(
                        symbol=symbol,
                        timeframe=timeframe,
                        timestamp=ts,
                        open=o,
                        high=h,
                        low=l,
                        close=c,
                        volume=v,
                    )
                )

            # Move since to after last candle
            last_ts_ms = raw[-1][0]
            if last_ts_ms <= since_ms:
                # No progress — avoid infinite loop
                break
            since_ms = last_ts_ms + 1

            if len(raw) < limit_per_request:
                # No more data available
                break

            await asyncio.sleep(sleep_ms / 1000)

        logger.info("fetch_ohlcv.done", symbol=symbol, count=len(all_candles))
        return all_candles

    async def fetch_funding_rates(
        self,
        symbol: str,
        since: datetime,
        until: datetime,
        limit_per_request: int = 1000,
        sleep_ms: int = 100,
    ) -> list[FundingRateSchema]:
        """Fetch historical funding rates with pagination."""
        # Switch to futures for funding rate data
        futures_exchange = ccxt_async.binance(
            {
                "enableRateLimit": True,
                "options": {"defaultType": "future"},
            }
        )

        all_rates: list[FundingRateSchema] = []
        since_ms = int(since.timestamp() * 1000)
        until_ms = int(until.timestamp() * 1000)

        logger.info(
            "fetch_funding.start",
            symbol=symbol,
            since=since.isoformat(),
            until=until.isoformat(),
        )

        try:
            while since_ms < until_ms:
                raw = await futures_exchange.fetch_funding_rate_history(
                    symbol,
                    since=since_ms,
                    limit=limit_per_request,
                )

                if not raw:
                    break

                for entry in raw:
                    ts = datetime.fromtimestamp(entry["timestamp"] / 1000, tz=timezone.utc)
                    if ts >= until:
                        break
                    all_rates.append(
                        FundingRateSchema(
                            symbol=symbol,
                            timestamp=ts,
                            funding_rate=entry["fundingRate"],
                            mark_price=entry.get("markPrice"),
                        )
                    )

                last_ts_ms = raw[-1]["timestamp"]
                if last_ts_ms <= since_ms:
                    break
                since_ms = last_ts_ms + 1

                if len(raw) < limit_per_request:
                    break

                await asyncio.sleep(sleep_ms / 1000)
        finally:
            await futures_exchange.close()

        logger.info("fetch_funding.done", symbol=symbol, count=len(all_rates))
        return all_rates


def compute_date_range(days: int) -> tuple[datetime, datetime]:
    """Compute (since, until) for the last N days."""
    until = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    since = until - timedelta(days=days)
    return since, until

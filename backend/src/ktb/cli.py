"""KTB CLI — grows with each phase."""

import typer

app = typer.Typer(
    name="ktb",
    help="KTB — Ketav Trading Bot CLI",
    no_args_is_help=True,
)


@app.command()
def version():
    """Print the KTB version."""
    from ktb import __version__

    typer.echo(f"KTB v{__version__}")


@app.command()
def check():
    """Verify environment: DB connection, Redis, key imports."""
    import asyncio

    async def _check():
        errors = []

        # Check DB
        try:
            from sqlalchemy import text

            from ktb.models.base import engine

            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            typer.echo("[OK] PostgreSQL connected")
        except Exception as e:
            errors.append(f"[FAIL] PostgreSQL: {e}")
            typer.echo(errors[-1])

        # Check Redis
        try:
            import redis.asyncio as aioredis

            from ktb.config.settings import settings

            r = aioredis.from_url(settings.redis_url)
            await r.ping()
            await r.aclose()
            typer.echo("[OK] Redis connected")
        except Exception as e:
            errors.append(f"[FAIL] Redis: {e}")
            typer.echo(errors[-1])

        # Check key imports
        for lib in ["ccxt", "talib", "numpy", "fastapi", "structlog"]:
            try:
                __import__(lib)
                typer.echo(f"[OK] import {lib}")
            except ImportError as e:
                errors.append(f"[FAIL] import {lib}: {e}")
                typer.echo(errors[-1])

        if errors:
            raise typer.Exit(code=1)
        typer.echo("\nAll checks passed.")

    asyncio.run(_check())


@app.command()
def fetch_data(
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("4h", help="Candle timeframe: 1h, 4h, 1d"),
    days: int = typer.Option(180, help="Number of days of history to fetch"),
    funding: bool = typer.Option(False, help="Also fetch funding rates"),
):
    """Fetch historical OHLCV data from Binance and store in PostgreSQL."""
    import asyncio

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)

    async def _fetch():
        from ktb.data.candle_store import CandleStore
        from ktb.data.fetcher import BinanceDataFetcher, compute_date_range
        from ktb.models.base import async_session_factory

        since, until = compute_date_range(days)
        fetcher = BinanceDataFetcher()

        try:
            typer.echo(f"Fetching {symbol} {timeframe} candles for last {days} days...")
            candles = await fetcher.fetch_ohlcv(symbol, tf, since, until)
            typer.echo(f"Fetched {len(candles)} candles from Binance")

            async with async_session_factory() as session:
                store = CandleStore(session)
                inserted = await store.bulk_upsert_candles(candles)
                total = await store.get_candle_count(symbol, tf)
                typer.echo(f"Inserted {inserted} new candles (total in DB: {total})")

                if funding:
                    typer.echo(f"Fetching {symbol} funding rates...")
                    rates = await fetcher.fetch_funding_rates(symbol, since, until)
                    typer.echo(f"Fetched {len(rates)} funding rate records")
                    fr_inserted = await store.bulk_upsert_funding_rates(rates)
                    typer.echo(f"Inserted {fr_inserted} new funding rate records")
        finally:
            await fetcher.close()

        typer.echo("Done.")

    asyncio.run(_fetch())


if __name__ == "__main__":
    app()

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


@app.command()
def run_backtest(
    start_date: str = typer.Option(..., help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option(..., help="End date YYYY-MM-DD"),
    capital: float = typer.Option(3000.0, help="Initial capital in USDT"),
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("4h", help="Candle timeframe"),
):
    """Run a backtest on historical data and save results to DB."""
    import asyncio
    import json
    from datetime import datetime as dt

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date)
    end = dt.fromisoformat(end_date)

    async def _run():
        from sqlalchemy import select

        from ktb.backtesting.engine import BacktestConfig, BacktestEngine
        from ktb.data.candle_store import CandleStore
        from ktb.models.backtest import BacktestRun, BacktestTrade
        from ktb.models.base import async_session_factory
        from ktb.models.candle import Candle

        typer.echo(f"Loading {symbol} {timeframe} candles from {start_date} to {end_date}...")

        async with async_session_factory() as session:
            store = CandleStore(session)

            # Load candles with warmup period (33 days before start for EMA200)
            warmup_start = dt(start.year, start.month, start.day)
            from datetime import timedelta

            warmup_start = start - timedelta(days=40)

            candles = await store.get_candles(symbol, tf, warmup_start, end)

            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            typer.echo(f"Loaded {len(candles)} candles (including warmup)")

            # Load funding rates
            funding_candles = await store.get_funding_rates(symbol, warmup_start, end)
            funding_rates = [(fr.timestamp, fr.funding_rate) for fr in funding_candles]
            typer.echo(f"Loaded {len(funding_rates)} funding rate records")

            # Configure and run backtest
            config = BacktestConfig(initial_capital=capital)
            engine = BacktestEngine(config)

            typer.echo("Running backtest...")
            result = engine.run(candles, funding_rates=funding_rates or None)

            # Display results
            m = result.metrics
            typer.echo("\n--- Backtest Results ---")
            typer.echo(f"Period: {result.timestamps[0].date()} to {result.timestamps[-1].date()}")
            typer.echo(f"Initial Capital:    ${capital:,.2f}")
            typer.echo(f"Final Equity:       ${m.final_equity:,.2f}")
            typer.echo(f"Total Return:       {m.total_return_pct:+.2f}%")
            typer.echo(f"Annualized Return:  {m.annualized_return_pct:+.2f}%")
            typer.echo(f"Sharpe Ratio:       {m.sharpe_ratio:.2f}")
            typer.echo(f"Sortino Ratio:      {m.sortino_ratio:.2f}")
            typer.echo(f"Max Drawdown:       {m.max_drawdown_pct:.2f}%")
            typer.echo(f"Max DD Duration:    {m.max_drawdown_duration_bars} bars")
            typer.echo(f"Win Rate:           {m.win_rate:.1f}%")
            typer.echo(f"Profit Factor:      {m.profit_factor:.2f}")
            typer.echo(f"Calmar Ratio:       {m.calmar_ratio:.2f}")
            typer.echo(f"Total Trades:       {m.total_trades}")
            typer.echo(f"Total Fees:         ${m.total_fees:,.2f}")

            # Save to DB
            config_dict = {
                "initial_capital": config.initial_capital,
                "grid_capital": config.grid_capital,
                "momentum_capital": config.momentum_capital,
                "arb_capital": config.arb_capital,
            }

            run = BacktestRun(
                start_date=result.timestamps[0],
                end_date=result.timestamps[-1],
                status="completed",
                config_json=json.dumps(config_dict),
                initial_capital=capital,
                final_equity=m.final_equity,
                total_return_pct=m.total_return_pct,
                annualized_return_pct=m.annualized_return_pct,
                sharpe_ratio=m.sharpe_ratio,
                sortino_ratio=m.sortino_ratio,
                max_drawdown_pct=m.max_drawdown_pct,
                max_drawdown_duration_bars=m.max_drawdown_duration_bars,
                win_rate=m.win_rate,
                profit_factor=m.profit_factor,
                calmar_ratio=m.calmar_ratio,
                total_trades=m.total_trades,
                total_fees=m.total_fees,
                equity_curve_json=json.dumps(result.equity_curve),
                regime_history_json=json.dumps(result.regimes),
            )
            session.add(run)
            await session.flush()

            # Save trades
            for trade in result.trades:
                from datetime import datetime as dt_cls

                trade_ts = dt_cls.fromisoformat(trade["timestamp"])
                bt = BacktestTrade(
                    run_id=run.id,
                    timestamp=trade_ts,
                    symbol=trade["symbol"],
                    side=trade["side"],
                    amount=trade["amount"],
                    price=trade["price"],
                    fee=trade["fee"],
                    pnl=trade["pnl"],
                    strategy=trade["strategy"],
                )
                session.add(bt)

            await session.commit()
            typer.echo(f"\nResults saved to DB (run_id={run.id}, {len(result.trades)} trades)")

    asyncio.run(_run())


if __name__ == "__main__":
    app()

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
    start_date: str = typer.Option("", help="Override start date YYYY-MM-DD (ignores --days)"),
    end_date: str = typer.Option("", help="Override end date YYYY-MM-DD (ignores --days)"),
    funding: bool = typer.Option(False, help="Also fetch funding rates"),
):
    """Fetch historical OHLCV data from Binance and store in PostgreSQL."""
    import asyncio

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)

    async def _fetch():
        from datetime import datetime as dt
        from datetime import timezone

        from ktb.data.candle_store import CandleStore
        from ktb.data.fetcher import BinanceDataFetcher, compute_date_range
        from ktb.models.base import async_session_factory

        if start_date and end_date:
            since = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
            until = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)
            typer.echo(f"Fetching {symbol} {timeframe} candles from {start_date} to {end_date}...")
        else:
            since, until = compute_date_range(days)
            typer.echo(f"Fetching {symbol} {timeframe} candles for last {days} days...")

        fetcher = BinanceDataFetcher()

        try:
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


@app.command(name="sync-cycle-indicators")
def sync_cycle_indicators(
    full: bool = typer.Option(False, help="Full backfill from 2017 (vs incremental)"),
):
    """Sync cycle-top indicators from free APIs into PostgreSQL.

    Fetches BTC daily data from Binance, CoinMetrics, and Blockchain.info.
    Computes 16 indicators (8 price-derived + 8 on-chain) and stores daily.
    Incremental by default (last 30 days). Use --full for complete backfill.
    """
    import asyncio

    async def _sync():
        from ktb.data.cycle_indicator_store import CycleIndicatorStore
        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            store = CycleIndicatorStore(session)
            count_before = await store.get_count()
            typer.echo(f"Current rows in DB: {count_before}")

            upserted = await store.sync(full=full)
            count_after = await store.get_count()
            typer.echo(f"\nSync complete. Upserted: {upserted}, Total rows: {count_after}")

    asyncio.run(_sync())


@app.command()
def list_versions():
    """List all available strategy versions with key parameters."""
    from ktb.config.versions import list_versions as _list_versions

    versions = _list_versions()
    if not versions:
        typer.echo("No strategy versions found.")
        raise typer.Exit(code=1)

    for v in versions:
        typer.echo(f"\n{'='*50}")
        typer.echo(f"  {v.name}: {v.description}")
        typer.echo(f"{'='*50}")
        typer.echo(f"  Capital:  grid={v.capital.grid} / momentum={v.capital.momentum} / arb={v.capital.arb}")
        typer.echo(f"  Regime:   switch={v.regime.switch_to_threshold} / stay={v.regime.stay_threshold} / confirm={v.regime.confirm_candles} / hold={v.regime.min_hold_bars}")
        typer.echo(f"  Grid:     range={v.grid.grid_range_pct} / levels={v.grid.num_levels} / SL={v.grid.stop_loss_pct} / ATR mult={v.grid.atr_range_mult}")
        typer.echo(f"  Momentum: leverage={v.momentum.max_leverage}x / RSI={v.momentum.rsi_lower}-{v.momentum.rsi_upper} / vol mult={v.momentum.volume_mult}")
        typer.echo(f"  Arb:      entry={v.funding_arb.entry_rate_threshold} / exit={v.funding_arb.exit_rate_threshold}")


@app.command()
def run_backtest(
    start_date: str = typer.Option(..., help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option(..., help="End date YYYY-MM-DD"),
    capital: float = typer.Option(3000.0, help="Initial capital in USDT"),
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("4h", help="Candle timeframe"),
    version: str = typer.Option("v2", help="Strategy version name (e.g. v1, v2)"),
):
    """Run a backtest on historical data and save results to DB."""
    import asyncio
    import json
    from datetime import datetime as dt

    from ktb.config.versions import load_version
    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date)
    end = dt.fromisoformat(end_date)

    # Load strategy version
    try:
        strat_version = load_version(version)
    except FileNotFoundError:
        typer.echo(f"Version '{version}' not found. Run 'ktb list-versions' to see available versions.")
        raise typer.Exit(code=1)

    typer.echo(f"Using strategy version: {strat_version.name} — {strat_version.description}")

    async def _run():
        from ktb.backtesting.engine import BacktestConfig, BacktestEngine
        from ktb.data.candle_store import CandleStore
        from ktb.models.backtest import BacktestRun, BacktestTrade
        from ktb.models.base import async_session_factory

        typer.echo(f"Loading {symbol} {timeframe} candles from {start_date} to {end_date}...")

        async with async_session_factory() as session:
            store = CandleStore(session)

            # Load candles with warmup period (40 days before start for EMA200)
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

            # Configure and run backtest using version params for capital
            config = BacktestConfig(
                initial_capital=capital,
                grid_capital=strat_version.capital.grid,
                momentum_capital=strat_version.capital.momentum,
                arb_capital=strat_version.capital.arb,
                version=strat_version,
            )
            engine = BacktestEngine(config)

            typer.echo("Running backtest...")
            result = engine.run(candles, funding_rates=funding_rates or None)

            # Display results
            m = result.metrics
            typer.echo(f"\n--- Backtest Results ({strat_version.name}) ---")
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

            # Save to DB — config_json includes full version params for reproducibility
            config_dict = {
                "initial_capital": config.initial_capital,
                "grid_capital": config.grid_capital,
                "momentum_capital": config.momentum_capital,
                "arb_capital": config.arb_capital,
                "version": strat_version.to_dict(),
            }

            run = BacktestRun(
                start_date=result.timestamps[0],
                end_date=result.timestamps[-1],
                status="completed",
                version_name=strat_version.name,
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
            typer.echo(f"\nResults saved to DB (run_id={run.id}, version={strat_version.name}, {len(result.trades)} trades)")

    asyncio.run(_run())


@app.command()
def sweep_grid(
    start_date: str = typer.Option("2021-01-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2025-12-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital per grid run in USDT"),
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("4h", help="Candle timeframe"),
    workers: int = typer.Option(0, help="Number of worker processes (0 = auto)"),
):
    """Run grid strategy parameter sweep across time periods."""
    import asyncio
    import json
    from datetime import datetime as dt
    from datetime import timedelta

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    from datetime import timezone
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _sweep():
        from ktb.data.candle_store import CandleStore
        from ktb.models.base import async_session_factory
        from ktb.models.sweep import ParamSweepRun
        from ktb.sweep.param_sweep import ParameterSweep, generate_param_combos

        async with async_session_factory() as session:
            store = CandleStore(session)

            # Load candles with warmup (40 days for EMA200)
            warmup_start = start - timedelta(days=40)
            candles = await store.get_candles(symbol, tf, warmup_start, end)

            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            typer.echo(f"Loaded {len(candles)} candles (including warmup)")

            # Convert to numpy arrays
            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            # Find the index where actual analysis starts (after warmup)
            actual_start_idx = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    actual_start_idx = i
                    break

            # Use only data from actual start onward for periods,
            # but pass full arrays so indicators have warmup context
            sweep = ParameterSweep(
                symbol=symbol,
                timestamps=timestamps[actual_start_idx:],
                opens=opens[actual_start_idx:],
                highs=highs[actual_start_idx:],
                lows=lows[actual_start_idx:],
                closes=closes[actual_start_idx:],
                volumes=volumes[actual_start_idx:],
                capital=capital,
                workers=workers if workers > 0 else None,
            )

            param_combos = generate_param_combos()
            periods = sweep.compute_periods()

            typer.echo(f"Sweep ID: {sweep.sweep_id}")
            typer.echo(f"Parameter combos: {len(param_combos)}")
            typer.echo(f"Time periods: {len(periods)}")
            typer.echo(f"Total runs: {len(param_combos) * len(periods)}")
            typer.echo(f"Workers: {sweep.workers}")

            typer.echo("\nPeriods:")
            for p in periods:
                typer.echo(
                    f"  {p.label}: {p.start_date.date()} to {p.end_date.date()} "
                    f"[{p.market_condition.market_label}]"
                )

            def progress(completed: int, total: int) -> None:
                typer.echo(f"  Progress: {completed}/{total} ({completed * 100 // total}%)")

            typer.echo(f"\nRunning {len(param_combos) * len(periods)} backtests...")
            results = sweep.run(param_combos, progress_callback=progress)

            # Batch insert results
            typer.echo(f"\nSaving {len(results)} results to DB...")
            for r in results:
                params_dict = {
                    "grid_range_pct": r.backtest.params.grid_range_pct,
                    "num_levels": r.backtest.params.num_levels,
                    "stop_loss_pct": r.backtest.params.stop_loss_pct,
                    "atr_range_mult": r.backtest.params.atr_range_mult,
                    "recalibrate_hours": r.backtest.params.recalibrate_hours,
                    "recalibrate_shift_pct": r.backtest.params.recalibrate_shift_pct,
                    "min_range_pct": r.backtest.params.min_range_pct,
                    "max_range_pct": r.backtest.params.max_range_pct,
                }
                m = r.backtest.metrics

                # Determine period dates from the period label
                # (we stored per-period info in the result)
                period_start_dt = None
                period_end_dt = None
                for p in periods:
                    if p.label == r.period_label:
                        period_start_dt = p.start_date
                        period_end_dt = p.end_date
                        break

                run = ParamSweepRun(
                    sweep_id=sweep.sweep_id,
                    strategy="grid",
                    period_start=period_start_dt,
                    period_end=period_end_dt,
                    period_label=r.period_label,
                    avg_return_pct=r.market_condition.avg_return_pct,
                    avg_volatility=r.market_condition.avg_volatility,
                    avg_adx=r.market_condition.avg_adx,
                    market_label=r.market_condition.market_label,
                    params_json=json.dumps(params_dict),
                    grid_range_pct=r.backtest.params.grid_range_pct,
                    num_levels=r.backtest.params.num_levels,
                    stop_loss_pct=r.backtest.params.stop_loss_pct,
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
                )
                session.add(run)

            await session.commit()
            typer.echo(f"\nSaved {len(results)} results to DB (sweep_id={sweep.sweep_id})")

    asyncio.run(_sweep())


@app.command()
def sweep_report(
    sweep_id: str = typer.Option("latest", help="Sweep ID (or 'latest')"),
    metric: str = typer.Option("sharpe_ratio", help="Metric to rank by"),
    top_n: int = typer.Option(5, help="Top N results per category"),
):
    """Analyze results of a grid parameter sweep."""
    import asyncio

    async def _report():
        from ktb.models.base import async_session_factory
        from ktb.sweep.analysis import SweepAnalyzer

        async with async_session_factory() as session:
            analyzer = SweepAnalyzer(session)

            # Resolve sweep_id
            sid = sweep_id
            if sid == "latest":
                sid = await analyzer.get_latest_sweep_id()
                if not sid:
                    typer.echo("No sweep results found in DB.")
                    raise typer.Exit(code=1)

            # Summary
            summary = await analyzer.sweep_summary(sid)
            if not summary:
                typer.echo(f"No results found for sweep_id={sid}")
                raise typer.Exit(code=1)

            typer.echo(f"\nSWEEP REPORT: {sid}")
            typer.echo(f"  Total runs: {summary['total_runs']}")
            typer.echo(f"  Periods: {summary['num_periods']}")
            typer.echo(f"  Param combos: {summary['num_combos']}")

            # Market conditions by period
            conditions = await analyzer.market_condition_summary(sid)
            typer.echo(f"\n--- Market Conditions by Period ---")
            for c in conditions:
                typer.echo(
                    f"  {c['period_label']:10s} {c['market_label']:30s} "
                    f"ret={c['return_pct']:+.1f}%  vol={c['volatility']:.4f}  adx={c['adx']:.1f}"
                )

            # Consistency scores
            consistency = await analyzer.consistency_scores(sid, top_n=top_n)
            typer.echo(f"\n--- Top {top_n} Most Consistent Params ---")
            for i, c in enumerate(consistency, 1):
                typer.echo(
                    f"  #{i}: range={c['grid_range_pct']:.0%} levels={c['num_levels']} "
                    f"SL={c['stop_loss_pct']:.0%} — "
                    f"profitable {c['profitable_periods']}/{c['total_periods']} "
                    f"({c['profitable_pct']:.0f}%) "
                    f"avg_sharpe={c['avg_sharpe']:.2f} "
                    f"avg_return={c['avg_return']:+.1f}% "
                    f"avg_dd={c['avg_drawdown']:.1f}%"
                )

            # Best params by market condition
            best = await analyzer.best_params_by_condition(sid, metric=metric, top_n=top_n)
            typer.echo(f"\n--- Best Params by Market Condition (by {metric}) ---")
            for label, params_list in sorted(best.items()):
                typer.echo(f"  [{label}]")
                for p in params_list:
                    typer.echo(
                        f"    #{p['rank']}: range={p['grid_range_pct']:.0%} "
                        f"levels={p['num_levels']} SL={p['stop_loss_pct']:.0%} — "
                        f"avg_sharpe={p['avg_sharpe']:.2f} "
                        f"ret={p['avg_return']:+.1f}% "
                        f"dd={p['avg_drawdown']:.1f}%"
                    )

    asyncio.run(_report())


@app.command()
def regime_accuracy(
    sweep_id: str = typer.Option("latest", help="Sweep ID (or 'latest') for ground truth"),
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("4h", help="Candle timeframe"),
    start_date: str = typer.Option("2021-01-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2025-12-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital for cost estimation"),
):
    """Measure regime detector accuracy against sweep ground truth."""
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from sqlalchemy import text

        from ktb.data.candle_store import CandleStore
        from ktb.indicators.engine import IndicatorEngine
        from ktb.models.base import async_session_factory
        from ktb.sweep.analysis import SweepAnalyzer

        async with async_session_factory() as session:
            store = CandleStore(session)
            analyzer = SweepAnalyzer(session)

            # Resolve sweep_id
            sid = sweep_id
            if sid == "latest":
                sid = await analyzer.get_latest_sweep_id()
                if not sid:
                    typer.echo("No sweep results found in DB.")
                    raise typer.Exit(code=1)

            # Load candles
            warmup_start = start - timedelta(days=40)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            # Find actual start index
            actual_start_idx = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    actual_start_idx = i
                    break

            # Slice to analysis period
            ts_arr = np.array(timestamps[actual_start_idx:])
            o = opens[actual_start_idx:]
            h = highs[actual_start_idx:]
            l = lows[actual_start_idx:]
            c = closes[actual_start_idx:]
            v = volumes[actual_start_idx:]

            # Compute indicators
            engine = IndicatorEngine()
            indicators = engine.compute_full(o, h, l, c, v)

            typer.echo(f"Loaded {len(ts_arr)} candles for analysis")
            typer.echo(f"Using sweep_id={sid} for ground truth")

            # Build ground truth from sweep results
            # Get periods from sweep and their best returns
            result = await session.execute(
                text("""
                    SELECT period_label,
                           MIN(period_start) as period_start,
                           MAX(period_end) as period_end,
                           MAX(total_return_pct) as best_return_pct
                    FROM param_sweep_runs
                    WHERE sweep_id = :sweep_id
                    GROUP BY period_label
                    ORDER BY period_label
                """),
                {"sweep_id": sid},
            )
            rows = result.fetchall()

            if not rows:
                typer.echo(f"No sweep results found for sweep_id={sid}")
                raise typer.Exit(code=1)

            # Map period labels to candle indices
            from ktb.sweep.param_sweep import ParameterSweep

            sweep_obj = ParameterSweep(
                symbol=symbol,
                timestamps=timestamps[actual_start_idx:],
                opens=o, highs=h, lows=l, closes=c, volumes=v,
                capital=capital,
            )
            periods = sweep_obj.compute_periods()

            period_map = {p.label: p for p in periods}
            sweep_period_results = []
            for row in rows:
                label = row[0]
                if label in period_map:
                    p = period_map[label]
                    sweep_period_results.append({
                        "period_label": label,
                        "start_idx": p.start_idx,
                        "end_idx": p.end_idx,
                        "best_return_pct": float(row[3]),
                    })

            # Run analysis
            from ktb.analysis.regime_accuracy import RegimeAccuracyAnalyzer

            ra = RegimeAccuracyAnalyzer(ts_arr, o, h, l, c, v, indicators)
            detector_regimes = ra.run_detector()
            ground_truth = ra.build_ground_truth(sweep_period_results)
            report = ra.compare(detector_regimes, ground_truth, capital=capital)

            # Print report
            typer.echo(f"\n{'='*60}")
            typer.echo("  REGIME DETECTOR ACCURACY REPORT")
            typer.echo(f"{'='*60}")
            typer.echo(f"\nConfusion Matrix:")
            typer.echo(f"  True Positive  (RANGING + profitable):    {report.true_positive}")
            typer.echo(f"  False Positive (RANGING + unprofitable):  {report.false_positive}")
            typer.echo(f"  False Negative (TRENDING + profitable):   {report.false_negative}")
            typer.echo(f"  True Negative  (TRENDING + unprofitable): {report.true_negative}")
            typer.echo(f"\nMetrics:")
            typer.echo(f"  Accuracy:  {report.accuracy:.1%}")
            typer.echo(f"  Precision: {report.precision:.1%}")
            typer.echo(f"  Recall:    {report.recall:.1%}")
            typer.echo(f"  F1 Score:  {report.f1:.1%}")
            typer.echo(f"\nLag Analysis:")
            typer.echo(f"  Avg lag:   {report.avg_lag_candles:.1f} candles")
            typer.echo(f"  Max lag:   {report.max_lag_candles} candles")
            typer.echo(f"\nCost of Misdetection:")
            typer.echo(f"  FP cost (grid ON in bad periods):  ${report.fp_cost_usd:,.2f}")
            typer.echo(f"  FN cost (grid OFF in good periods): ${report.fn_cost_usd:,.2f}")
            typer.echo(f"\nPer-Period Detail:")
            for p in report.period_results:
                typer.echo(
                    f"  {p['period_label']:10s} [{p['classification']}] "
                    f"ranging={p['ranging_pct']:.0f}% "
                    f"best_ret={p['best_return_pct']:+.1f}% "
                    f"lag={p['lag_candles']}"
                )

    asyncio.run(_run())


@app.command()
def grid_signals(
    sweep_id: str = typer.Option("latest", help="Sweep ID to get best grid params from"),
    grid_range_pct: float = typer.Option(0.0, help="Grid range (0 = use best from sweep)"),
    num_levels: int = typer.Option(0, help="Grid levels (0 = use best from sweep)"),
    stop_loss_pct: float = typer.Option(0.0, help="Stop loss (0 = use best from sweep)"),
    window_bars: int = typer.Option(42, help="Rolling PnL window in bars (42 ~ 7d for 4h)"),
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("4h", help="Candle timeframe"),
    start_date: str = typer.Option("2021-01-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2025-12-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital per grid run in USDT"),
):
    """Find grid profitability inflection points and indicator signals."""
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from sqlalchemy import text

        from ktb.data.candle_store import CandleStore
        from ktb.indicators.engine import IndicatorEngine
        from ktb.models.base import async_session_factory
        from ktb.sweep.analysis import SweepAnalyzer
        from ktb.sweep.grid_backtest import GridSweepParams

        async with async_session_factory() as session:
            store = CandleStore(session)

            # Resolve grid params from sweep if not provided
            grp = grid_range_pct
            nl = num_levels
            slp = stop_loss_pct

            if grp == 0.0 or nl == 0 or slp == 0.0:
                analyzer = SweepAnalyzer(session)
                sid = sweep_id
                if sid == "latest":
                    sid = await analyzer.get_latest_sweep_id()
                    if not sid:
                        typer.echo("No sweep results found. Provide grid params explicitly.")
                        raise typer.Exit(code=1)

                # Get the most consistent param combo
                consistency = await analyzer.consistency_scores(sid, top_n=1)
                if not consistency:
                    typer.echo("No consistency scores found.")
                    raise typer.Exit(code=1)
                best = consistency[0]
                if grp == 0.0:
                    grp = best["grid_range_pct"]
                if nl == 0:
                    nl = best["num_levels"]
                if slp == 0.0:
                    slp = best["stop_loss_pct"]
                typer.echo(f"Using best params from sweep: range={grp:.0%} levels={nl} SL={slp:.0%}")

            grid_params = GridSweepParams(
                grid_range_pct=grp,
                num_levels=nl,
                stop_loss_pct=slp,
            )

            # Load candles
            warmup_start = start - timedelta(days=40)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            actual_start_idx = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    actual_start_idx = i
                    break

            ts_arr = np.array(timestamps[actual_start_idx:])
            o = opens[actual_start_idx:]
            h = highs[actual_start_idx:]
            l = lows[actual_start_idx:]
            c_arr = closes[actual_start_idx:]
            v = volumes[actual_start_idx:]

            engine = IndicatorEngine()
            indicators = engine.compute_full(o, h, l, c_arr, v)

            typer.echo(f"Loaded {len(ts_arr)} candles")
            typer.echo(f"Running full grid backtest with window={window_bars} bars...")

            from ktb.analysis.grid_profitability import GridProfitabilityAnalyzer

            gpa = GridProfitabilityAnalyzer(
                ts_arr, o, h, l, c_arr, v, indicators, grid_params, capital,
            )

            # Run backtest
            equity_curve = gpa.run_full_backtest()
            typer.echo(f"Backtest complete. Final equity: ${equity_curve[-1]:,.2f}")

            # Rolling PnL
            rolling_pnl = gpa.compute_rolling_pnl(equity_curve, window_bars)
            valid_pnl = rolling_pnl[~np.isnan(rolling_pnl)]
            typer.echo(f"Rolling PnL range: ${valid_pnl.min():,.2f} to ${valid_pnl.max():,.2f}")

            # Inflection points
            inflections = gpa.find_inflection_points(rolling_pnl)
            typer.echo(f"\nFound {len(inflections)} inflection points:")
            for ip in inflections:
                typer.echo(
                    f"  [{ip.direction:>13s}] idx={ip.idx:6d} "
                    f"ts={ip.timestamp} "
                    f"pnl: ${ip.rolling_pnl_before:+.2f} -> ${ip.rolling_pnl_after:+.2f}"
                )

            # Indicator analysis
            profile = gpa.analyze_indicators_at_inflections(inflections)
            typer.echo(f"\nIndicator Profile at Transitions:")
            typer.echo(f"  Grid-ON transitions ({len(profile.on_snapshots)} samples):")
            for k, v_val in profile.grid_on_means.items():
                typer.echo(f"    {k:25s} = {v_val:.4f}")
            typer.echo(f"  Grid-OFF transitions ({len(profile.off_snapshots)} samples):")
            for k, v_val in profile.grid_off_means.items():
                typer.echo(f"    {k:25s} = {v_val:.4f}")

            # Threshold classifier
            classifier = gpa.build_threshold_classifier(profile)
            typer.echo(f"\nThreshold Classifier Rules:")
            for rule in classifier.rules:
                typer.echo(
                    f"  Grid ON when {rule.indicator} {rule.operator} {rule.threshold:.4f} "
                    f"(accuracy={rule.accuracy:.1%})"
                )
            typer.echo(f"  Combined accuracy (top 3): {classifier.combined_accuracy:.1%}")

    asyncio.run(_run())


@app.command()
def detector_sweep(
    grid_range_pct: float = typer.Option(0.10, help="Grid range pct"),
    num_levels: int = typer.Option(35, help="Number of grid levels"),
    stop_loss_pct: float = typer.Option(0.08, help="Stop loss pct"),
    capital: float = typer.Option(1200.0, help="Capital per run in USDT"),
    workers: int = typer.Option(0, help="Worker processes (0 = auto)"),
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("4h", help="Candle timeframe"),
    start_date: str = typer.Option("2021-01-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2025-12-31", help="End date YYYY-MM-DD"),
):
    """Sweep regime detector parameters with grid gating backtest."""
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.analysis.detector_sweep import (
            DetectorParameterSweep,
            generate_detector_combos,
        )
        from ktb.data.candle_store import CandleStore
        from ktb.indicators.engine import IndicatorEngine
        from ktb.models.analysis import DetectorSweepRun
        from ktb.models.base import async_session_factory
        from ktb.sweep.grid_backtest import GridSweepParams

        grid_params = GridSweepParams(
            grid_range_pct=grid_range_pct,
            num_levels=num_levels,
            stop_loss_pct=stop_loss_pct,
        )

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=40)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            actual_start_idx = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    actual_start_idx = i
                    break

            ts_arr = np.array(timestamps[actual_start_idx:])
            o = opens[actual_start_idx:]
            h = highs[actual_start_idx:]
            l = lows[actual_start_idx:]
            c_arr = closes[actual_start_idx:]
            v = volumes[actual_start_idx:]

            engine = IndicatorEngine()
            indicators = engine.compute_full(o, h, l, c_arr, v)

            detector_combos = generate_detector_combos()

            sweep = DetectorParameterSweep(
                symbol=symbol,
                timestamps=ts_arr,
                opens=o, highs=h, lows=l, closes=c_arr, volumes=v,
                indicators=indicators,
                grid_params=grid_params,
                capital=capital,
                workers=workers if workers > 0 else None,
            )

            typer.echo(f"Sweep ID: {sweep.sweep_id}")
            typer.echo(f"Detector combos: {len(detector_combos)}")
            typer.echo(f"Grid params: range={grid_range_pct:.0%} levels={num_levels} SL={stop_loss_pct:.0%}")
            typer.echo(f"Data: {len(ts_arr)} bars")
            typer.echo(f"Workers: {sweep.workers}")

            def progress(completed: int, total: int) -> None:
                typer.echo(f"  Progress: {completed}/{total} ({completed * 100 // total}%)")

            typer.echo(f"\nRunning {len(detector_combos)} gated backtests...")
            results = sweep.run(detector_combos, progress_callback=progress)

            # Sort by total return
            results.sort(key=lambda r: r.metrics.total_return_pct, reverse=True)

            # Show top 10
            typer.echo(f"\nTop 10 by Total Return:")
            for i, r in enumerate(results[:10], 1):
                dp = r.detector_params
                m = r.metrics
                typer.echo(
                    f"  #{i}: switch={dp.switch_to_threshold} stay={dp.stay_threshold} "
                    f"confirm={dp.confirm_candles} hold={dp.min_hold_bars} "
                    f"smooth={dp.score_smooth_window} — "
                    f"ret={m.total_return_pct:+.1f}% sharpe={m.sharpe_ratio:.2f} "
                    f"dd={m.max_drawdown_pct:.1f}% "
                    f"grid_on={r.grid_on_pct:.0f}% switches={r.num_regime_switches}"
                )

            # Save all results to DB
            typer.echo(f"\nSaving {len(results)} results to DB...")
            for r in results:
                dp = r.detector_params
                m = r.metrics
                run = DetectorSweepRun(
                    sweep_id=sweep.sweep_id,
                    switch_to_threshold=dp.switch_to_threshold,
                    stay_threshold=dp.stay_threshold,
                    confirm_candles=dp.confirm_candles,
                    min_hold_bars=dp.min_hold_bars,
                    score_smooth_window=dp.score_smooth_window,
                    grid_range_pct=grid_range_pct,
                    num_levels=num_levels,
                    stop_loss_pct=stop_loss_pct,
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
                    grid_on_pct=r.grid_on_pct,
                    num_regime_switches=r.num_regime_switches,
                    total_bars=r.total_bars,
                )
                session.add(run)

            await session.commit()
            typer.echo(f"Saved {len(results)} results (sweep_id={sweep.sweep_id})")

    asyncio.run(_run())


@app.command()
def detector_report(
    sweep_id: str = typer.Option("latest", help="Detector sweep ID (or 'latest')"),
    metric: str = typer.Option("total_return_pct", help="Metric to rank by"),
    top_n: int = typer.Option(10, help="Top N results to show"),
):
    """Report on detector parameter sweep results."""
    import asyncio

    async def _report():
        from sqlalchemy import text

        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            # Resolve sweep_id
            sid = sweep_id
            if sid == "latest":
                result = await session.execute(
                    text("""
                        SELECT sweep_id FROM detector_sweep_runs
                        ORDER BY created_at DESC LIMIT 1
                    """),
                )
                row = result.fetchone()
                if not row:
                    typer.echo("No detector sweep results found.")
                    raise typer.Exit(code=1)
                sid = row[0]

            # Summary
            result = await session.execute(
                text("""
                    SELECT
                        COUNT(*) as total,
                        AVG(total_return_pct) as avg_return,
                        MAX(total_return_pct) as max_return,
                        MIN(total_return_pct) as min_return,
                        AVG(grid_on_pct) as avg_grid_on,
                        AVG(num_regime_switches) as avg_switches
                    FROM detector_sweep_runs
                    WHERE sweep_id = :sid
                """),
                {"sid": sid},
            )
            summary = result.fetchone()

            typer.echo(f"\nDETECTOR SWEEP REPORT: {sid}")
            typer.echo(f"  Total combos: {summary[0]}")
            typer.echo(f"  Return range: {summary[3]:+.1f}% to {summary[2]:+.1f}%")
            typer.echo(f"  Avg return: {summary[1]:+.1f}%")
            typer.echo(f"  Avg grid-on: {summary[4]:.0f}%")
            typer.echo(f"  Avg switches: {summary[5]:.0f}")

            # Top N by metric
            valid_metrics = {
                "total_return_pct", "sharpe_ratio", "sortino_ratio",
                "calmar_ratio", "profit_factor", "max_drawdown_pct",
            }
            if metric not in valid_metrics:
                typer.echo(f"Invalid metric. Valid: {valid_metrics}")
                raise typer.Exit(code=1)

            order = "ASC" if metric == "max_drawdown_pct" else "DESC"
            result = await session.execute(
                text(f"""
                    SELECT
                        switch_to_threshold, stay_threshold,
                        confirm_candles, min_hold_bars, score_smooth_window,
                        total_return_pct, sharpe_ratio, max_drawdown_pct,
                        grid_on_pct, num_regime_switches,
                        win_rate, profit_factor, total_trades
                    FROM detector_sweep_runs
                    WHERE sweep_id = :sid
                    ORDER BY {metric} {order}
                    LIMIT :top_n
                """),
                {"sid": sid, "top_n": top_n},
            )
            rows = result.fetchall()

            typer.echo(f"\n--- Top {top_n} by {metric} ---")
            for i, row in enumerate(rows, 1):
                typer.echo(
                    f"  #{i}: switch={row[0]} stay={row[1]} confirm={row[2]} "
                    f"hold={row[3]} smooth={row[4]}"
                )
                typer.echo(
                    f"       ret={row[5]:+.1f}% sharpe={row[6]:.2f} "
                    f"dd={row[7]:.1f}% grid_on={row[8]:.0f}% "
                    f"switches={row[9]} trades={row[12]}"
                )

            # Grid-on percentage analysis
            result = await session.execute(
                text("""
                    SELECT
                        CASE
                            WHEN grid_on_pct < 25 THEN '<25%'
                            WHEN grid_on_pct < 50 THEN '25-50%'
                            WHEN grid_on_pct < 75 THEN '50-75%'
                            ELSE '75-100%'
                        END as bucket,
                        COUNT(*) as cnt,
                        AVG(total_return_pct) as avg_return,
                        AVG(sharpe_ratio) as avg_sharpe
                    FROM detector_sweep_runs
                    WHERE sweep_id = :sid
                    GROUP BY bucket
                    ORDER BY bucket
                """),
                {"sid": sid},
            )
            rows = result.fetchall()
            typer.echo(f"\n--- Grid-On % Analysis ---")
            for row in rows:
                typer.echo(
                    f"  {row[0]:10s}: {row[1]:4d} combos, "
                    f"avg_ret={row[2]:+.1f}%, avg_sharpe={row[3]:.2f}"
                )

    asyncio.run(_report())


@app.command()
def continuous_analysis(
    sweep_id: str = typer.Option("latest", help="Sweep ID for ground truth"),
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2021-02-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
):
    """Analyze profitability at continuous time-range level, not quarter boundaries.

    Merges consecutive profitable/unprofitable quarters into ranges, then
    tests indicator signals at daily/weekly/monthly to find the minimum
    timeframe needed for the market predictor.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from sqlalchemy import text

        from ktb.data.candle_store import CandleStore
        from ktb.indicators.engine import IndicatorEngine
        from ktb.models.base import async_session_factory
        from ktb.sweep.analysis import SweepAnalyzer
        from ktb.sweep.param_sweep import ParameterSweep

        async with async_session_factory() as session:
            store = CandleStore(session)
            analyzer = SweepAnalyzer(session)

            # Resolve sweep_id
            sid = sweep_id
            if sid == "latest":
                sid = await analyzer.get_latest_sweep_id()
                if not sid:
                    typer.echo("No sweep results found in DB.")
                    raise typer.Exit(code=1)

            # Load candles with warmup
            warmup_start = start - timedelta(days=40)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            # Find actual start index
            actual_start_idx = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    actual_start_idx = i
                    break

            ts_arr = np.array(timestamps[actual_start_idx:])
            o = opens[actual_start_idx:]
            h = highs[actual_start_idx:]
            l = lows[actual_start_idx:]
            c_arr = closes[actual_start_idx:]
            v = volumes[actual_start_idx:]

            typer.echo(f"Loaded {len(ts_arr)} candles ({timeframe})")
            typer.echo(f"Sweep ID: {sid}")

            # Get sweep period results
            engine = IndicatorEngine()
            indicators = engine.compute_full(o, h, l, c_arr, v)

            # Build quarter info from sweep
            sweep_obj = ParameterSweep(
                symbol=symbol,
                timestamps=timestamps[actual_start_idx:],
                opens=o, highs=h, lows=l, closes=c_arr, volumes=v,
                capital=1200.0,
            )
            periods = sweep_obj.compute_periods()
            period_map = {p.label: p for p in periods}

            result = await session.execute(
                text("""
                    SELECT period_label,
                           MIN(period_start) as period_start,
                           MAX(period_end) as period_end,
                           MAX(total_return_pct) as best_return_pct
                    FROM param_sweep_runs
                    WHERE sweep_id = :sweep_id
                    GROUP BY period_label
                    ORDER BY period_label
                """),
                {"sweep_id": sid},
            )
            rows = result.fetchall()

            quarter_info = []
            for row in rows:
                label = row[0]
                if label in period_map:
                    p = period_map[label]
                    quarter_info.append({
                        "period_label": label,
                        "start_idx": p.start_idx,
                        "end_idx": p.end_idx,
                        "best_return_pct": float(row[3]),
                    })

            typer.echo(f"Quarters from sweep: {len(quarter_info)}")

            # Run continuous analysis
            from ktb.analysis.continuous_classifier import ContinuousClassifier

            cc = ContinuousClassifier(ts_arr, o, h, l, c_arr, v)
            analysis = cc.run_full_analysis(quarter_info)

            # Print results
            typer.echo(f"\n{'='*70}")
            typer.echo("  CONTINUOUS TIME-RANGE ANALYSIS")
            typer.echo(f"{'='*70}")

            typer.echo(f"\n--- Continuous Ranges (merged quarters) ---")
            for i, r in enumerate(analysis.ranges, 1):
                status = "PROFITABLE" if r.profitable else "UNPROFITABLE"
                typer.echo(
                    f"  Range {i}: {r.start_date.strftime('%Y-%m-%d')} to "
                    f"{r.end_date.strftime('%Y-%m-%d')} ({r.duration_days:.0f} days)"
                )
                typer.echo(
                    f"           [{status}] quarters={r.quarters} "
                    f"avg_ret={r.avg_return_pct:+.1f}% bars={r.n_bars_5m:,}"
                )

            typer.echo(f"\n--- Indicator Analysis by Timeframe ---")
            for signal in analysis.timeframe_signals:
                typer.echo(f"\n  [{signal.timeframe.upper()}] ({signal.n_bars} bars)")
                typer.echo(
                    f"    EMA spread (ema9-ema21)/ema21:"
                    f"  threshold={signal.ema_spread_threshold:.6f}"
                    f"  accuracy={signal.ema_spread_accuracy:.1%}"
                )
                typer.echo(
                    f"    EMA200 distance (close-ema200)/ema200:"
                    f"  threshold={signal.ema200_dist_threshold:.6f}"
                    f"  accuracy={signal.ema200_dist_accuracy:.1%}"
                )
                typer.echo(
                    f"    RSI:"
                    f"  threshold={signal.rsi_threshold:.2f}"
                    f"  accuracy={signal.rsi_accuracy:.1%}"
                )

                if signal.transition_details:
                    typer.echo(f"\n    Transition lead/lag analysis:")
                    for t in signal.transition_details:
                        lead_str = f"{t['lead_days']:+.1f} days" if t['lead_days'] is not None else "no signal"
                        typer.echo(
                            f"      {t['transition_date'][:10]} {t['direction']:20s} "
                            f"lead={lead_str}"
                        )

            # Rolling window analysis on daily data
            typer.echo(f"\n--- Rolling Window Analysis (daily data + smoothing) ---")
            typer.echo(f"  Question: what smoothing window on daily data gives the best")
            typer.echo(f"  accuracy vs responsiveness trade-off?")
            typer.echo(f"")
            rolling_results = cc.analyze_rolling_windows(analysis.ranges)

            # Group by indicator for clean display
            by_indicator: dict[str, list] = {}
            for r in rolling_results:
                by_indicator.setdefault(r["indicator"], []).append(r)

            for ind_name, rows in by_indicator.items():
                typer.echo(f"  {ind_name}:")
                for r in sorted(rows, key=lambda x: x["window_days"]):
                    w = r["window_days"]
                    label = f"{w}d avg" if w > 1 else "raw"
                    typer.echo(
                        f"    {label:>8s}: accuracy={r['accuracy']:.1%}"
                        f"  threshold={r['threshold']:.6f}"
                    )
                typer.echo()

            typer.echo(f"--- Recommendation ---")
            typer.echo(f"  Best timeframe: {analysis.best_timeframe}")
            typer.echo(f"  Best indicator: {analysis.best_indicator}")
            typer.echo(f"  Accuracy: {analysis.best_accuracy:.1%}")
            typer.echo(f"  Avg lead: {analysis.best_avg_lead_days:+.1f} days")

            # Find best rolling window
            best_rolling = max(rolling_results, key=lambda r: (r["accuracy"], -r["window_days"]))
            typer.echo(f"\n  Best rolling window:")
            typer.echo(
                f"    {best_rolling['indicator']} with "
                f"{best_rolling['window_days']}d smoothing = "
                f"{best_rolling['accuracy']:.1%} accuracy"
            )

    asyncio.run(_run())


@app.command()
def gated_backtest(
    grid_range_pct: float = typer.Option(0.06, help="Grid range pct"),
    num_levels: int = typer.Option(15, help="Number of grid levels"),
    stop_loss_pct: float = typer.Option(0.08, help="Stop loss pct"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2021-02-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
):
    """Run grid backtest gated by the actual signal from quarter classifier.

    Tests the signal that got 100% accuracy at quarter level:
    rolling 90-day avg of (EMA9-EMA21)/EMA21 on daily candles.

    Runs multiple configurations to find the best window/frequency combo,
    plus an ungated (always-on) baseline for comparison.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.indicators.engine import IndicatorEngine
        from ktb.models.base import async_session_factory
        from ktb.sweep.grid_backtest import GridSweepParams

        grid_params = GridSweepParams(
            grid_range_pct=grid_range_pct,
            num_levels=num_levels,
            stop_loss_pct=stop_loss_pct,
        )

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            # Find where measurement period starts (after warmup)
            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            o = opens
            h = highs
            l = lows
            c_arr = closes
            v = volumes

            measure_bars = len(ts_arr) - warmup_bars
            typer.echo(f"Data: {measure_bars:,} bars ({timeframe}), warmup: {warmup_bars:,} bars")
            typer.echo(f"Period: {timestamps[warmup_bars]} to {timestamps[-1]}")
            typer.echo(f"Grid: range={grid_range_pct:.0%} levels={num_levels} SL={stop_loss_pct:.0%}")
            typer.echo(f"Capital: ${capital:,.0f}")

            engine = IndicatorEngine()
            indicators = engine.compute_full(o, h, l, c_arr, v)

            from ktb.analysis.ema_gated_backtest import run_gated_backtest

            # Test configurations: signal × window × frequency
            configs = [
                # The exact signal from quarter classifier
                ("ema_spread", 90, "weekly", -0.000017),
                # Shorter windows for faster response
                ("ema_spread", 60, "weekly", -0.000017),
                ("ema_spread", 30, "weekly", -0.000017),
                # Daily check with the 90-day signal
                ("ema_spread", 90, "daily", -0.000017),
                # Monthly check (least switching)
                ("ema_spread", 90, "monthly", -0.000017),
                # EMA200 distance for comparison
                ("ema200_dist", 90, "weekly", -0.000260),
            ]

            typer.echo(f"\nSignal: rolling avg of (EMA9-EMA21)/EMA21 on daily candles")
            typer.echo(f"Testing {len(configs)} configurations...\n")

            all_results = []
            for i, (sig, window, freq, thresh) in enumerate(configs, 1):
                typer.echo(f"  [{i}/{len(configs)}] {sig} {window}d-avg checked {freq}...")

                r = run_gated_backtest(
                    symbol=symbol,
                    timestamps_5m=ts_arr,
                    opens_5m=o, highs_5m=h, lows_5m=l,
                    closes_5m=c_arr, volumes_5m=v,
                    indicators_5m=indicators,
                    grid_params=grid_params,
                    capital=capital,
                    signal_name=sig,
                    rolling_window_days=window,
                    check_frequency=freq,
                    threshold=thresh,
                    also_run_ungated=(i == 1),  # Only run ungated once
                    warmup_bars=warmup_bars,
                )
                all_results.append(r)
                typer.echo(
                    f"         equity=${r.metrics.final_equity:,.2f} "
                    f"ret={r.metrics.total_return_pct:+.1f}% "
                    f"sharpe={r.metrics.sharpe_ratio:.2f} "
                    f"dd={r.metrics.max_drawdown_pct:.1f}% "
                    f"grid_on={r.grid_on_pct:.0f}% "
                    f"switches={r.num_switches}"
                )

            # Print comparison table
            typer.echo(f"\n{'='*80}")
            typer.echo(f"  GATED BACKTEST RESULTS — COMPARISON")
            typer.echo(f"{'='*80}")

            # Header
            typer.echo(
                f"\n  {'Config':40s} {'Equity':>10s} {'Return':>8s} "
                f"{'Sharpe':>7s} {'MaxDD':>7s} {'ON%':>5s} {'Sw':>4s} {'Trades':>7s}"
            )
            typer.echo(f"  {'-'*40} {'-'*10} {'-'*8} {'-'*7} {'-'*7} {'-'*5} {'-'*4} {'-'*7}")

            # Ungated baseline
            um = all_results[0].ungated_metrics
            if um:
                typer.echo(
                    f"  {'UNGATED (always on)':40s} "
                    f"${um.final_equity:>9,.2f} {um.total_return_pct:>+7.1f}% "
                    f"{um.sharpe_ratio:>7.2f} {um.max_drawdown_pct:>6.1f}% "
                    f"{'100':>5s} {'—':>4s} {um.total_trades:>7,}"
                )

            # Each gated config
            for r in all_results:
                label = f"{r.signal_name} {r.rolling_window_days}d {r.check_frequency}"
                m = r.metrics
                typer.echo(
                    f"  {label:40s} "
                    f"${m.final_equity:>9,.2f} {m.total_return_pct:>+7.1f}% "
                    f"{m.sharpe_ratio:>7.2f} {m.max_drawdown_pct:>6.1f}% "
                    f"{r.grid_on_pct:>4.0f}% {r.num_switches:>4d} {m.total_trades:>7,}"
                )

            # Best gated result
            best = max(all_results, key=lambda r: r.metrics.total_return_pct)
            bm = best.metrics
            typer.echo(f"\n  Best gated config: {best.signal_name} {best.rolling_window_days}d {best.check_frequency}")
            typer.echo(f"    Return: {bm.total_return_pct:+.1f}% | Sharpe: {bm.sharpe_ratio:.2f} | MaxDD: {bm.max_drawdown_pct:.1f}%")

            if um:
                typer.echo(f"\n  vs Ungated:")
                typer.echo(f"    Return diff: {bm.total_return_pct - um.total_return_pct:+.1f}%")
                typer.echo(f"    Equity diff: ${bm.final_equity - um.final_equity:+,.2f}")
                typer.echo(f"    Sharpe diff: {bm.sharpe_ratio - um.sharpe_ratio:+.2f}")

    asyncio.run(_run())


@app.command()
def gated_periods(
    grid_range_pct: float = typer.Option(0.06, help="Grid range pct"),
    num_levels: int = typer.Option(15, help="Number of grid levels"),
    stop_loss_pct: float = typer.Option(0.08, help="Stop loss pct"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2021-02-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    rolling_window: int = typer.Option(90, help="Rolling window in days"),
    check_freq: str = typer.Option("daily", help="Check frequency: daily/weekly/monthly"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
):
    """Period-by-period breakdown of a single gated backtest config.

    Shows each ON/OFF segment with duration, return, annualized return,
    and BTC price action during that period.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.indicators.engine import IndicatorEngine
        from ktb.models.base import async_session_factory
        from ktb.sweep.grid_backtest import GridSweepParams

        grid_params = GridSweepParams(
            grid_range_pct=grid_range_pct,
            num_levels=num_levels,
            stop_loss_pct=stop_loss_pct,
        )

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            # Find where measurement period starts (after warmup)
            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            o = opens
            h = highs
            l = lows
            c_arr = closes
            v = volumes

            measure_bars = len(ts_arr) - warmup_bars
            typer.echo(f"Data: {measure_bars:,} bars ({timeframe}), warmup: {warmup_bars:,} bars")
            typer.echo(f"Period: {timestamps[warmup_bars]} to {timestamps[-1]}")
            typer.echo(f"Config: {signal_name} {rolling_window}d-avg checked {check_freq} (thresh={threshold})")
            typer.echo(f"Grid: range={grid_range_pct:.0%} levels={num_levels} SL={stop_loss_pct:.0%}")
            typer.echo(f"Capital: ${capital:,.0f}")

            engine = IndicatorEngine()
            indicators = engine.compute_full(o, h, l, c_arr, v)

            from ktb.analysis.ema_gated_backtest import run_gated_backtest

            r = run_gated_backtest(
                symbol=symbol,
                timestamps_5m=ts_arr,
                opens_5m=o, highs_5m=h, lows_5m=l,
                closes_5m=c_arr, volumes_5m=v,
                indicators_5m=indicators,
                grid_params=grid_params,
                capital=capital,
                signal_name=signal_name,
                rolling_window_days=rolling_window,
                check_frequency=check_freq,
                threshold=threshold,
                also_run_ungated=True,
                warmup_bars=warmup_bars,
            )

            m = r.metrics
            typer.echo(f"\nOverall: equity=${m.final_equity:,.2f} ret={m.total_return_pct:+.1f}% "
                       f"sharpe={m.sharpe_ratio:.2f} dd={m.max_drawdown_pct:.1f}% "
                       f"trades={m.total_trades} switches={r.num_switches}")

            if r.ungated_metrics:
                um = r.ungated_metrics
                typer.echo(f"Ungated: equity=${um.final_equity:,.2f} ret={um.total_return_pct:+.1f}% "
                           f"sharpe={um.sharpe_ratio:.2f} dd={um.max_drawdown_pct:.1f}%")

            # Period breakdown
            typer.echo(f"\n{'='*105}")
            typer.echo(f"  PERIOD-BY-PERIOD BREAKDOWN")
            typer.echo(f"{'='*105}")

            typer.echo(
                f"\n  {'#':>3s} {'State':5s} {'Start':12s} {'End':12s} "
                f"{'Days':>6s} {'Equity Start':>13s} {'Equity End':>11s} "
                f"{'Return':>8s} {'Ann.Ret':>8s} {'BTC':>10s} {'BTC%':>7s} {'Trades':>7s}"
            )
            typer.echo(
                f"  {'---':>3s} {'-----':5s} {'------------':12s} {'------------':12s} "
                f"{'------':>6s} {'-------------':>13s} {'-----------':>11s} "
                f"{'--------':>8s} {'--------':>8s} {'----------':>10s} {'-------':>7s} {'-------':>7s}"
            )

            on_total_return = 0.0
            on_total_days = 0.0
            off_total_return = 0.0
            off_total_days = 0.0

            for idx, p in enumerate(r.periods, 1):
                start_str = p.start_ts.strftime("%Y-%m-%d")
                end_str = p.end_ts.strftime("%Y-%m-%d")
                btc_range = f"${p.btc_start_price:,.0f}-{p.btc_end_price:,.0f}"

                typer.echo(
                    f"  {idx:3d} {p.state:5s} {start_str:12s} {end_str:12s} "
                    f"{p.duration_days:6.0f} ${p.start_equity:>12,.2f} ${p.end_equity:>10,.2f} "
                    f"{p.return_pct:>+7.1f}% {p.annualized_return_pct:>+7.1f}% "
                    f"{btc_range:>10s} {p.btc_return_pct:>+6.1f}% {p.trades:>7d}"
                )

                if p.state == "ON":
                    on_total_days += p.duration_days
                    # Compound: track multiplicatively
                    on_total_return = ((1 + on_total_return / 100) * (1 + p.return_pct / 100) - 1) * 100
                else:
                    off_total_days += p.duration_days
                    off_total_return = ((1 + off_total_return / 100) * (1 + p.return_pct / 100) - 1) * 100

            typer.echo(f"\n  Summary:")
            typer.echo(f"    ON periods:  {on_total_days:.0f} days, compounded return: {on_total_return:+.1f}%")
            typer.echo(f"    OFF periods: {off_total_days:.0f} days, compounded return: {off_total_return:+.1f}%")

            total_days = on_total_days + off_total_days
            if total_days > 0:
                typer.echo(f"    Time allocation: ON {on_total_days / total_days * 100:.0f}% / OFF {off_total_days / total_days * 100:.0f}%")

    asyncio.run(_run())


@app.command()
def strategy_compare(
    grid_range_pct: float = typer.Option(0.06, help="Grid range pct"),
    num_levels: int = typer.Option(15, help="Number of grid levels"),
    stop_loss_pct: float = typer.Option(0.08, help="Stop loss pct"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2021-02-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    rolling_window: int = typer.Option(90, help="Rolling window in days"),
    check_freq: str = typer.Option("daily", help="Check frequency: daily/weekly/monthly"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
):
    """Compare 3 strategies: gated grid, simple buy/sell on signal, and ungated grid.

    All use the same signal for ON/OFF decisions. Shows period-by-period
    breakdown for both gated grid and buy/sell.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.indicators.engine import IndicatorEngine
        from ktb.models.base import async_session_factory
        from ktb.sweep.grid_backtest import GridSweepParams

        grid_params = GridSweepParams(
            grid_range_pct=grid_range_pct,
            num_levels=num_levels,
            stop_loss_pct=stop_loss_pct,
        )

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            measure_bars = len(ts_arr) - warmup_bars

            typer.echo(f"Data: {measure_bars:,} bars ({timeframe}), warmup: {warmup_bars:,} bars")
            typer.echo(f"Period: {timestamps[warmup_bars]} to {timestamps[-1]}")
            typer.echo(f"Signal: {signal_name} {rolling_window}d-avg checked {check_freq} (thresh={threshold})")
            typer.echo(f"Grid: range={grid_range_pct:.0%} levels={num_levels} SL={stop_loss_pct:.0%}")
            typer.echo(f"Capital: ${capital:,.0f}")

            engine = IndicatorEngine()
            indicators = engine.compute_full(opens, highs, lows, closes, volumes)

            from ktb.analysis.ema_gated_backtest import (
                run_buy_sell_backtest,
                run_gated_backtest,
            )

            typer.echo(f"\nRunning 3 strategies...")

            # 1. Gated grid
            typer.echo(f"  [1/3] Gated grid...")
            grid_r = run_gated_backtest(
                symbol=symbol,
                timestamps_5m=ts_arr,
                opens_5m=opens, highs_5m=highs, lows_5m=lows,
                closes_5m=closes, volumes_5m=volumes,
                indicators_5m=indicators,
                grid_params=grid_params,
                capital=capital,
                signal_name=signal_name,
                rolling_window_days=rolling_window,
                check_frequency=check_freq,
                threshold=threshold,
                also_run_ungated=True,
                warmup_bars=warmup_bars,
            )

            # 2. Simple buy/sell
            typer.echo(f"  [2/3] Simple buy/sell on signal...")
            bs_r = run_buy_sell_backtest(
                timestamps_5m=ts_arr,
                closes_5m=closes,
                opens_5m=opens, highs_5m=highs, lows_5m=lows,
                volumes_5m=volumes,
                signal_name=signal_name,
                rolling_window_days=rolling_window,
                check_frequency=check_freq,
                threshold=threshold,
                capital=capital,
                warmup_bars=warmup_bars,
            )

            # 3. Buy-and-hold BTC (no signal)
            btc_start = float(closes[warmup_bars])
            btc_end = float(closes[-1])
            fee = capital * 0.001  # buy fee
            btc_hold_amount = (capital - fee) / btc_start
            btc_hold_equity = btc_hold_amount * btc_end * (1 - 0.001)  # sell fee
            btc_hold_return = (btc_hold_equity - capital) / capital * 100

            typer.echo(f"  [3/3] Buy-and-hold BTC...")

            # Summary comparison
            gm = grid_r.metrics
            um = grid_r.ungated_metrics

            typer.echo(f"\n{'='*85}")
            typer.echo(f"  STRATEGY COMPARISON")
            typer.echo(f"{'='*85}")

            typer.echo(
                f"\n  {'Strategy':30s} {'Equity':>10s} {'Return':>8s} "
                f"{'MaxDD':>7s} {'Trades':>7s} {'Fees':>8s}"
            )
            typer.echo(
                f"  {'-'*30} {'-'*10} {'-'*8} {'-'*7} {'-'*7} {'-'*8}"
            )

            # Buy-and-hold
            typer.echo(
                f"  {'BTC buy-and-hold':30s} "
                f"${btc_hold_equity:>9,.2f} {btc_hold_return:>+7.1f}% "
                f"{'—':>7s} {'2':>7s} {'—':>8s}"
            )

            # Ungated grid
            if um:
                typer.echo(
                    f"  {'Ungated grid (always on)':30s} "
                    f"${um.final_equity:>9,.2f} {um.total_return_pct:>+7.1f}% "
                    f"{um.max_drawdown_pct:>6.1f}% {um.total_trades:>7d} {'—':>8s}"
                )

            # Gated grid
            typer.echo(
                f"  {'Gated grid':30s} "
                f"${gm.final_equity:>9,.2f} {gm.total_return_pct:>+7.1f}% "
                f"{gm.max_drawdown_pct:>6.1f}% {gm.total_trades:>7d} {'—':>8s}"
            )

            # Simple buy/sell
            typer.echo(
                f"  {'Simple buy/sell on signal':30s} "
                f"${bs_r.final_equity:>9,.2f} {bs_r.total_return_pct:>+7.1f}% "
                f"{bs_r.max_drawdown_pct:>6.1f}% {bs_r.num_trades:>7d} "
                f"${bs_r.total_fees:>7,.2f}"
            )

            # Period comparison: grid vs buy/sell
            typer.echo(f"\n{'='*85}")
            typer.echo(f"  PERIOD-BY-PERIOD: GATED GRID vs SIMPLE BUY/SELL")
            typer.echo(f"{'='*85}")

            typer.echo(
                f"\n  {'#':>3s} {'State':5s} {'Period':25s} {'Days':>5s} "
                f"{'Grid Ret':>9s} {'B/S Ret':>9s} {'BTC Ret':>9s}"
            )
            typer.echo(
                f"  {'---':>3s} {'-----':5s} {'-'*25:25s} {'-----':>5s} "
                f"{'-'*9:>9s} {'-'*9:>9s} {'-'*9:>9s}"
            )

            # Match periods between grid and buy/sell by index
            max_periods = max(len(grid_r.periods), len(bs_r.periods))
            gi, bi = 0, 0

            while gi < len(grid_r.periods) or bi < len(bs_r.periods):
                gp = grid_r.periods[gi] if gi < len(grid_r.periods) else None
                bp = bs_r.periods[bi] if bi < len(bs_r.periods) else None

                if gp and bp and gp.state == bp.state:
                    period_str = f"{gp.start_ts.strftime('%Y-%m-%d')} → {gp.end_ts.strftime('%Y-%m-%d')}"
                    idx = gi + 1
                    typer.echo(
                        f"  {idx:3d} {gp.state:5s} {period_str:25s} {gp.duration_days:5.0f} "
                        f"{gp.return_pct:>+8.1f}% {bp.return_pct:>+8.1f}% {gp.btc_return_pct:>+8.1f}%"
                    )
                    gi += 1
                    bi += 1
                elif gp:
                    period_str = f"{gp.start_ts.strftime('%Y-%m-%d')} → {gp.end_ts.strftime('%Y-%m-%d')}"
                    typer.echo(
                        f"  {gi+1:3d} {gp.state:5s} {period_str:25s} {gp.duration_days:5.0f} "
                        f"{gp.return_pct:>+8.1f}% {'—':>9s} {gp.btc_return_pct:>+8.1f}%"
                    )
                    gi += 1
                else:
                    break

            # Totals
            grid_on_ret = 0.0
            grid_off_ret = 0.0
            bs_on_ret = 0.0
            bs_off_ret = 0.0

            for p in grid_r.periods:
                if p.state == "ON":
                    grid_on_ret = ((1 + grid_on_ret/100) * (1 + p.return_pct/100) - 1) * 100
                else:
                    grid_off_ret = ((1 + grid_off_ret/100) * (1 + p.return_pct/100) - 1) * 100

            for p in bs_r.periods:
                if p.state == "ON":
                    bs_on_ret = ((1 + bs_on_ret/100) * (1 + p.return_pct/100) - 1) * 100
                else:
                    bs_off_ret = ((1 + bs_off_ret/100) * (1 + p.return_pct/100) - 1) * 100

            typer.echo(f"\n  Compounded by state:")
            typer.echo(f"    ON periods:  Grid {grid_on_ret:>+7.1f}%  |  Buy/Sell {bs_on_ret:>+7.1f}%")
            typer.echo(f"    OFF periods: Grid {grid_off_ret:>+7.1f}%  |  Buy/Sell {bs_off_ret:>+7.1f}%")

    asyncio.run(_run())


# ── Gate signal dispatcher (EMA or cycle indicator) ──


async def _get_gate_signal(
    *,
    gate_type: str,
    ts_arr,
    opens,
    highs,
    lows,
    closes,
    volumes,
    signal_name: str,
    rolling_window: int,
    check_freq: str,
    threshold: float,
    cycle_indicator: str,
    cycle_percentile: float,
    cycle_direction: str,
    session,
) -> tuple:
    """Dispatch to EMA gate or cycle indicator gate.

    Returns (gate_signal, gate_label) where gate_signal is a bool array
    aligned to 5m bars and gate_label is a human-readable description.
    """
    import numpy as np

    from ktb.analysis.ema_gated_backtest import _compute_gated_signal

    if gate_type == "ema":
        gate_signal = _compute_gated_signal(
            ts_arr, opens, highs, lows, closes, volumes,
            signal_name=signal_name,
            rolling_window_days=rolling_window,
            check_frequency=check_freq,
            threshold=threshold,
        )
        gate_label = f"{signal_name} {rolling_window}d thresh={threshold}"
        return gate_signal, gate_label

    elif gate_type == "cycle":
        from ktb.analysis.ema_gated_backtest import _compute_cycle_gate_signal
        from ktb.data.cycle_indicator_store import CycleIndicatorStore

        ci_store = CycleIndicatorStore(session)
        dates, matrix, columns = await ci_store.get_indicators()
        if len(dates) == 0:
            raise typer.Exit("No cycle indicator data. Run 'ktb sync-cycle' first.")

        gate_signal = _compute_cycle_gate_signal(
            timestamps_5m=ts_arr,
            cycle_dates=dates,
            cycle_matrix=matrix,
            cycle_columns=columns,
            indicator_name=cycle_indicator,
            percentile_threshold=cycle_percentile,
            direction=cycle_direction,
        )
        dir_sym = "<" if cycle_direction == "below" else ">"
        gate_label = f"cycle:{cycle_indicator} {dir_sym} p{cycle_percentile:.0f}"
        return gate_signal, gate_label

    else:
        raise typer.Exit(f"Unknown gate_type: {gate_type}. Use 'ema' or 'cycle'.")


@app.command(name="momentum-compare")
def momentum_compare(
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2018-05-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    rolling_window: int = typer.Option(90, help="Rolling window in days"),
    check_freq: str = typer.Option("daily", help="Check frequency: daily/weekly/monthly"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
    trail_pct: float = typer.Option(10.0, help="Trailing stop %"),
    trail_reentry: str = typer.Option("immediate", help="Trailing stop re-entry: immediate/ema/none"),
    fast_ema: int = typer.Option(9, help="EMA crossover fast period"),
    slow_ema: int = typer.Option(21, help="EMA crossover slow period"),
    rsi_buy: float = typer.Option(35.0, help="RSI buy level"),
    rsi_sell: float = typer.Option(70.0, help="RSI sell level"),
    gate_type: str = typer.Option("ema", help="Gate type: ema or cycle"),
    cycle_indicator: str = typer.Option("rainbow_band", help="Cycle indicator name"),
    cycle_percentile: float = typer.Option(40.0, help="Percentile threshold"),
    cycle_direction: str = typer.Option("below", help="Direction: below or above"),
):
    """Compare momentum strategies during ON periods.

    Runs 4 strategies on the same data and signal:
    1. Baseline simple buy/sell
    2. Trailing stop (buy at ON, exit on X% drawdown from peak)
    3. EMA crossover (trade daily EMA crosses within ON)
    4. RSI pullback (buy RSI dips, sell RSI peaks within ON)
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            measure_bars = len(ts_arr) - warmup_bars

            typer.echo(f"Data: {measure_bars:,} bars ({timeframe}), warmup: {warmup_bars:,} bars")
            typer.echo(f"Period: {timestamps[warmup_bars]} to {timestamps[-1]}")
            typer.echo(f"Capital: ${capital:,.0f}")

            # Compute gating signal once (expensive)
            from ktb.analysis.ema_gated_backtest import run_buy_sell_backtest

            typer.echo(f"\nComputing gating signal...")
            gate_signal, gate_label = await _get_gate_signal(
                gate_type=gate_type, ts_arr=ts_arr,
                opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
                signal_name=signal_name, rolling_window=rolling_window,
                check_freq=check_freq, threshold=threshold,
                cycle_indicator=cycle_indicator, cycle_percentile=cycle_percentile,
                cycle_direction=cycle_direction, session=session,
            )
            typer.echo(f"Gate: {gate_label}")

            # Pre-compute daily data for EMA crossover and RSI strategies
            from ktb.analysis.momentum_strategies import (
                resample_to_daily,
                run_ema_crossover,
                run_rsi_pullback,
                run_trailing_stop,
            )

            daily_data = resample_to_daily(ts_arr, opens, highs, lows, closes, volumes)

            typer.echo(f"Running 4 strategies...")

            # 1. Baseline buy/sell
            typer.echo(f"  [1/4] Baseline buy/sell...")
            bs_r = run_buy_sell_backtest(
                timestamps_5m=ts_arr, closes_5m=closes,
                opens_5m=opens, highs_5m=highs, lows_5m=lows,
                volumes_5m=volumes,
                signal_name=signal_name,
                rolling_window_days=rolling_window,
                check_frequency=check_freq,
                threshold=threshold,
                capital=capital,
                warmup_bars=warmup_bars,
            )

            # 2. Trailing stop
            typer.echo(f"  [2/4] Trailing stop ({trail_pct}%, {trail_reentry})...")
            ts_r = run_trailing_stop(
                timestamps_5m=ts_arr, closes_5m=closes, highs_5m=highs,
                gate_signal=gate_signal, daily_data=daily_data,
                trail_pct=trail_pct, reentry=trail_reentry,
                capital=capital, warmup_bars=warmup_bars,
            )

            # 3. EMA crossover
            typer.echo(f"  [3/4] EMA crossover ({fast_ema}/{slow_ema})...")
            ema_r = run_ema_crossover(
                timestamps_5m=ts_arr, closes_5m=closes,
                gate_signal=gate_signal, daily_data=daily_data,
                fast_period=fast_ema, slow_period=slow_ema,
                capital=capital, warmup_bars=warmup_bars,
            )

            # 4. RSI pullback
            typer.echo(f"  [4/4] RSI pullback ({rsi_buy}/{rsi_sell})...")
            rsi_r = run_rsi_pullback(
                timestamps_5m=ts_arr, closes_5m=closes,
                gate_signal=gate_signal, daily_data=daily_data,
                rsi_buy=rsi_buy, rsi_sell=rsi_sell,
                capital=capital, warmup_bars=warmup_bars,
            )

            # Buy-and-hold baseline
            btc_start = float(closes[warmup_bars])
            btc_end = float(closes[-1])
            fee = capital * 0.001
            btc_hold = (capital - fee) / btc_start
            btc_hold_equity = btc_hold * btc_end * (1 - 0.001)
            btc_hold_return = (btc_hold_equity - capital) / capital * 100

            # Print comparison table
            typer.echo(f"\n{'='*95}")
            typer.echo(f"  MOMENTUM STRATEGY COMPARISON — {symbol}")
            typer.echo(f"{'='*95}")

            typer.echo(
                f"\n  {'Strategy':34s} {'Equity':>10s} {'Return':>8s} "
                f"{'MaxDD':>7s} {'Trades':>7s} {'WinRate':>8s} {'Fees':>8s}"
            )
            typer.echo(
                f"  {'-'*34} {'-'*10} {'-'*8} {'-'*7} {'-'*7} {'-'*8} {'-'*8}"
            )

            # Buy-and-hold
            typer.echo(
                f"  {'Buy-and-hold':34s} "
                f"${btc_hold_equity:>9,.2f} {btc_hold_return:>+7.1f}% "
                f"{'—':>7s} {'2':>7s} {'—':>8s} {'—':>8s}"
            )

            # Baseline buy/sell
            typer.echo(
                f"  {'Baseline buy/sell':34s} "
                f"${bs_r.final_equity:>9,.2f} {bs_r.total_return_pct:>+7.1f}% "
                f"{bs_r.max_drawdown_pct:>6.1f}% {bs_r.num_trades:>7d} "
                f"{'—':>8s} ${bs_r.total_fees:>7,.2f}"
            )

            # Momentum strategies
            for r in [ts_r, ema_r, rsi_r]:
                typer.echo(
                    f"  {r.name + ' (' + r.params + ')':34s} "
                    f"${r.final_equity:>9,.2f} {r.total_return_pct:>+7.1f}% "
                    f"{r.max_drawdown_pct:>6.1f}% {r.num_trades:>7d} "
                    f"{r.win_rate:>6.1f}% ${r.total_fees:>7,.2f}"
                )

            typer.echo(f"\n{'='*95}")

    asyncio.run(_run())


@app.command(name="ema-tf-compare")
def ema_tf_compare(
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2018-05-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    rolling_window: int = typer.Option(90, help="Rolling window in days"),
    check_freq: str = typer.Option("daily", help="Check frequency: daily/weekly/monthly"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
    fast_ema: int = typer.Option(9, help="EMA crossover fast period"),
    slow_ema: int = typer.Option(21, help="EMA crossover slow period"),
    gate_type: str = typer.Option("ema", help="Gate type: ema or cycle"),
    cycle_indicator: str = typer.Option("rainbow_band", help="Cycle indicator name"),
    cycle_percentile: float = typer.Option(40.0, help="Percentile threshold"),
    cycle_direction: str = typer.Option("below", help="Direction: below or above"),
):
    """Compare EMA crossover at different sub-timeframes (4h, 8h, 12h, daily).

    Tests whether faster signal checking improves returns or reduces drawdown
    compared to the daily EMA crossover baseline.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            measure_bars = len(ts_arr) - warmup_bars

            typer.echo(f"Data: {measure_bars:,} bars ({timeframe}), warmup: {warmup_bars:,} bars")
            typer.echo(f"Period: {timestamps[warmup_bars]} to {timestamps[-1]}")
            typer.echo(f"Capital: ${capital:,.0f}")
            typer.echo(f"EMA: {fast_ema}/{slow_ema}")

            from ktb.analysis.ema_gated_backtest import run_buy_sell_backtest

            typer.echo(f"\nComputing gating signal...")
            gate_signal, gate_label = await _get_gate_signal(
                gate_type=gate_type, ts_arr=ts_arr,
                opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
                signal_name=signal_name, rolling_window=rolling_window,
                check_freq=check_freq, threshold=threshold,
                cycle_indicator=cycle_indicator, cycle_percentile=cycle_percentile,
                cycle_direction=cycle_direction, session=session,
            )
            typer.echo(f"Gate: {gate_label}")

            from ktb.analysis.momentum_strategies import run_ema_crossover_tf

            sub_tfs = [240, 480, 720, 1440]  # 4h, 8h, 12h, daily
            results = []

            typer.echo(f"Running {len(sub_tfs)} timeframes...")
            for idx, stf in enumerate(sub_tfs):
                label = f"{stf // 60}h" if stf < 1440 else "daily"
                typer.echo(f"  [{idx+1}/{len(sub_tfs)}] EMA {fast_ema}/{slow_ema} on {label}...")
                r = run_ema_crossover_tf(
                    timestamps_5m=ts_arr, closes_5m=closes,
                    gate_signal=gate_signal,
                    fast_period=fast_ema, slow_period=slow_ema,
                    sub_tf_minutes=stf,
                    capital=capital, warmup_bars=warmup_bars,
                )
                results.append(r)

            # Baseline buy/sell for reference
            bs_r = run_buy_sell_backtest(
                timestamps_5m=ts_arr, closes_5m=closes,
                opens_5m=opens, highs_5m=highs, lows_5m=lows,
                volumes_5m=volumes,
                signal_name=signal_name,
                rolling_window_days=rolling_window,
                check_frequency=check_freq,
                threshold=threshold,
                capital=capital,
                warmup_bars=warmup_bars,
            )

            # Buy-and-hold
            btc_start = float(closes[warmup_bars])
            btc_end = float(closes[-1])
            fee = capital * 0.001
            btc_hold = (capital - fee) / btc_start
            btc_hold_equity = btc_hold * btc_end * (1 - 0.001)
            btc_hold_return = (btc_hold_equity - capital) / capital * 100

            typer.echo(f"\n{'='*95}")
            typer.echo(f"  EMA CROSSOVER TIMEFRAME COMPARISON — {symbol}")
            typer.echo(f"{'='*95}")

            typer.echo(
                f"\n  {'Strategy':34s} {'Equity':>10s} {'Return':>8s} "
                f"{'MaxDD':>7s} {'Trades':>7s} {'WinRate':>8s} {'Fees':>8s}"
            )
            typer.echo(
                f"  {'-'*34} {'-'*10} {'-'*8} {'-'*7} {'-'*7} {'-'*8} {'-'*8}"
            )

            typer.echo(
                f"  {'Buy-and-hold':34s} "
                f"${btc_hold_equity:>9,.2f} {btc_hold_return:>+7.1f}% "
                f"{'—':>7s} {'2':>7s} {'—':>8s} {'—':>8s}"
            )

            typer.echo(
                f"  {'Baseline buy/sell':34s} "
                f"${bs_r.final_equity:>9,.2f} {bs_r.total_return_pct:>+7.1f}% "
                f"{bs_r.max_drawdown_pct:>6.1f}% {bs_r.num_trades:>7d} "
                f"{'—':>8s} ${bs_r.total_fees:>7,.2f}"
            )

            for r in results:
                typer.echo(
                    f"  {r.name + ' (' + r.params + ')':34s} "
                    f"${r.final_equity:>9,.2f} {r.total_return_pct:>+7.1f}% "
                    f"{r.max_drawdown_pct:>6.1f}% {r.num_trades:>7d} "
                    f"{r.win_rate:>6.1f}% ${r.total_fees:>7,.2f}"
                )

            typer.echo(f"\n{'='*95}")

    asyncio.run(_run())


@app.command(name="filter-compare")
def filter_compare(
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2018-05-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    rolling_window: int = typer.Option(90, help="Rolling window in days"),
    check_freq: str = typer.Option("daily", help="Check frequency: daily/weekly/monthly"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
    fast_ema: int = typer.Option(9, help="EMA crossover fast period"),
    slow_ema: int = typer.Option(21, help="EMA crossover slow period"),
    fine_tf: int = typer.Option(720, help="Fine timeframe in minutes (720=12h)"),
    gate_type: str = typer.Option("ema", help="Gate type: ema or cycle"),
    cycle_indicator: str = typer.Option("rainbow_band", help="Cycle indicator name"),
    cycle_percentile: float = typer.Option(40.0, help="Percentile threshold"),
    cycle_direction: str = typer.Option("below", help="Direction: below or above"),
):
    """Test indicator entry filters on hybrid EMA crossover.

    Tests 3 cross-asset filters (bb_position, rsi_slope_5, ema9_slope_5)
    individually, in pairs, and all three together.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone
    from itertools import combinations

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            fine_label = f"{fine_tf // 60}h" if fine_tf < 1440 else "daily"

            typer.echo(f"Data: {len(ts_arr) - warmup_bars:,} bars, warmup: {warmup_bars:,}")
            typer.echo(f"Strategy: Hybrid daily+{fine_label} EMA {fast_ema}/{slow_ema}")

            # 1. Gate signal
            typer.echo(f"Computing gating signal...")
            gate_signal, gate_label = await _get_gate_signal(
                gate_type=gate_type, ts_arr=ts_arr,
                opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
                signal_name=signal_name, rolling_window=rolling_window,
                check_freq=check_freq, threshold=threshold,
                cycle_indicator=cycle_indicator, cycle_percentile=cycle_percentile,
                cycle_direction=cycle_direction, session=session,
            )
            typer.echo(f"Gate: {gate_label}")

            # 2. Resample to fine TF and compute indicators
            from ktb.analysis.momentum_strategies import (
                _resample_to_tf,
                resample_to_tf_ohlcv,
                run_ema_crossover_hybrid,
                run_filtered_hybrid,
            )
            from ktb.analysis.trade_analyzer import compute_tf_indicators

            typer.echo(f"Computing {fine_label} indicators...")
            tf_data = resample_to_tf_ohlcv(
                ts_arr, opens, highs, lows, closes, volumes, fine_tf,
            )
            tf_indicators = compute_tf_indicators(tf_data)

            # Pre-build fine-TF bar lookup (shared across all runs)
            n = len(ts_arr)
            fine_keys, fine_groups, fine_closes, fine_key_to_idx = _resample_to_tf(
                ts_arr, closes, fine_tf,
            )
            bar_fine_key: list[str | None] = [None] * n
            for key, indices in fine_groups.items():
                for idx in indices:
                    bar_fine_key[idx] = key

            # 3. Define the 3 filters
            F_BB = ("bb_position", ">", 0.85)
            F_RSI = ("rsi_slope_5", ">", 0.0)
            F_EMA = ("ema9_slope_5", ">", 0.0)
            all_filters = [F_BB, F_RSI, F_EMA]
            filter_labels = {
                F_BB: "BB>0.85",
                F_RSI: "RSIslope>0",
                F_EMA: "EMA9slope>0",
            }

            results = []

            # Baseline: no filters
            typer.echo(f"  [1/8] Baseline (no filter)...")
            r = run_ema_crossover_hybrid(
                timestamps_5m=ts_arr, closes_5m=closes,
                gate_signal=gate_signal,
                fast_period=fast_ema, slow_period=slow_ema,
                fine_tf_minutes=fine_tf,
                capital=capital, warmup_bars=warmup_bars,
            )
            r.name = "No filter"
            r.params = "baseline"
            results.append(r)

            # Singles
            step = 2
            for f in all_filters:
                lbl = filter_labels[f]
                typer.echo(f"  [{step}/8] {lbl}...")
                r = run_filtered_hybrid(
                    timestamps_5m=ts_arr, closes_5m=closes,
                    gate_signal=gate_signal,
                    tf_indicators=tf_indicators,
                    tf_key_to_idx=tf_data.tf_key_to_idx,
                    bar_fine_key=bar_fine_key,
                    filters=[f],
                    fast_period=fast_ema, slow_period=slow_ema,
                    fine_tf_minutes=fine_tf,
                    capital=capital, warmup_bars=warmup_bars,
                    label=lbl,
                )
                results.append(r)
                step += 1

            # Pairs
            for f1, f2 in combinations(all_filters, 2):
                lbl = f"{filter_labels[f1]} + {filter_labels[f2]}"
                typer.echo(f"  [{step}/8] {lbl}...")
                r = run_filtered_hybrid(
                    timestamps_5m=ts_arr, closes_5m=closes,
                    gate_signal=gate_signal,
                    tf_indicators=tf_indicators,
                    tf_key_to_idx=tf_data.tf_key_to_idx,
                    bar_fine_key=bar_fine_key,
                    filters=[f1, f2],
                    fast_period=fast_ema, slow_period=slow_ema,
                    fine_tf_minutes=fine_tf,
                    capital=capital, warmup_bars=warmup_bars,
                    label=lbl,
                )
                results.append(r)
                step += 1

            # All three
            lbl = "BB + RSI + EMA9"
            typer.echo(f"  [{step}/8] {lbl}...")
            r = run_filtered_hybrid(
                timestamps_5m=ts_arr, closes_5m=closes,
                gate_signal=gate_signal,
                tf_indicators=tf_indicators,
                tf_key_to_idx=tf_data.tf_key_to_idx,
                bar_fine_key=bar_fine_key,
                filters=all_filters,
                fast_period=fast_ema, slow_period=slow_ema,
                fine_tf_minutes=fine_tf,
                capital=capital, warmup_bars=warmup_bars,
                label=lbl,
            )
            results.append(r)

            # Print
            typer.echo(f"\n{'='*103}")
            typer.echo(f"  INDICATOR FILTER COMPARISON — {symbol} — Hybrid daily+{fine_label}")
            typer.echo(f"  Filters: bb_position>0.85, rsi_slope_5>0, ema9_slope_5>0")
            typer.echo(f"{'='*103}")

            typer.echo(
                f"\n  {'Filter':>38s} {'Equity':>10s} {'Return':>8s} "
                f"{'MaxDD':>7s} {'Trades':>7s} {'WinRate':>8s} {'Fees':>8s}"
            )
            typer.echo(
                f"  {'-'*38} {'-'*10} {'-'*8} {'-'*7} {'-'*7} {'-'*8} {'-'*8}"
            )

            for r in results:
                wr_str = f"{r.win_rate:>6.1f}%" if r.num_trades > 0 else "—".rjust(7)
                typer.echo(
                    f"  {r.name:>38s} "
                    f"${r.final_equity:>9,.2f} {r.total_return_pct:>+7.1f}% "
                    f"{r.max_drawdown_pct:>6.1f}% {r.num_trades:>7d} "
                    f"{wr_str} ${r.total_fees:>7,.2f}"
                )

            typer.echo(f"\n{'='*103}")

    asyncio.run(_run())


@app.command(name="gate-multi")
def gate_multi(
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2018-05-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
    fast_ema: int = typer.Option(9, help="EMA fast period"),
    slow_ema: int = typer.Option(21, help="EMA slow period"),
    fine_tf: int = typer.Option(720, help="Fine TF minutes (720=12h)"),
    gate_type: str = typer.Option("ema", help="Gate type: ema or cycle"),
    cycle_indicator: str = typer.Option("rainbow_band", help="Cycle indicator name"),
    cycle_percentile: float = typer.Option(40.0, help="Percentile threshold"),
    cycle_direction: str = typer.Option("below", help="Direction: below or above"),
    cycle_indicators: str = typer.Option(
        "",
        help="Comma-separated cycle indicators for multi comparison (cycle gate only)",
    ),
):
    """Multi-window gate analysis: 30d, 60d, 90d signals compared and combined.

    For EMA gates: computes gate signals at 3 rolling windows, shows transitions,
    tests combination strategies (all-3, 2-of-3, any-1).

    For cycle gates: compares multiple indicators at the same percentile threshold.
    Use --cycle-indicators to specify which (e.g. 'rainbow_band,thermocap_multiple,mvrv_ratio').
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            fine_label = f"{fine_tf // 60}h" if fine_tf < 1440 else "daily"

            if gate_type == "cycle":
                # ── Cycle gate multi-indicator comparison ──
                from ktb.analysis.ema_gated_backtest import (
                    CYCLE_INDICATOR_NAMES,
                    _compute_cycle_gate_signal,
                )
                from ktb.data.cycle_indicator_store import CycleIndicatorStore

                ci_store = CycleIndicatorStore(session)
                dates, matrix, columns = await ci_store.get_indicators()
                if len(dates) == 0:
                    typer.echo("No cycle indicator data. Run 'ktb sync-cycle' first.")
                    raise typer.Exit(code=1)

                # Parse indicator list
                if cycle_indicators:
                    ind_list = [s.strip() for s in cycle_indicators.split(",")]
                else:
                    ind_list = [cycle_indicator, "thermocap_multiple", "mvrv_ratio"]

                dir_sym = "<" if cycle_direction == "below" else ">"
                gate_signals = {}
                for ind_name in ind_list:
                    label = f"{ind_name} {dir_sym} p{cycle_percentile:.0f}"
                    typer.echo(f"Computing cycle gate: {label}...")
                    gate_signals[label] = _compute_cycle_gate_signal(
                        timestamps_5m=ts_arr,
                        cycle_dates=dates,
                        cycle_matrix=matrix,
                        cycle_columns=columns,
                        indicator_name=ind_name,
                        percentile_threshold=cycle_percentile,
                        direction=cycle_direction,
                    )

                # Build combination signals
                n = len(ts_arr)
                labels = list(gate_signals.keys())
                sigs = [gate_signals[l] for l in labels]

                combo_all = np.array([
                    all(bool(s[i]) for s in sigs) for i in range(n)
                ])
                combo_2of = np.array([
                    sum(bool(s[i]) for s in sigs) >= 2 for i in range(n)
                ])
                combo_any = np.array([
                    any(bool(s[i]) for s in sigs) for i in range(n)
                ])

                all_gates = {}
                for label in labels:
                    all_gates[label] = gate_signals[label]
                if len(sigs) >= 2:
                    all_gates[f"ALL {len(sigs)}"] = combo_all
                    all_gates[f"2+ of {len(sigs)}"] = combo_2of
                    all_gates[f"ANY 1 of {len(sigs)}"] = combo_any
            else:
                # ── EMA gate multi-window comparison (original) ──
                from ktb.analysis.ema_gated_backtest import _compute_gated_signal

                windows = [30, 60, 90]
                gate_signals = {}
                for w in windows:
                    typer.echo(f"Computing {w}d gate signal...")
                    gate_signals[w] = _compute_gated_signal(
                        ts_arr, opens, highs, lows, closes, volumes,
                        signal_name=signal_name,
                        rolling_window_days=w,
                        check_frequency="daily",
                        threshold=threshold,
                    )

                # ── Build combination signals ──
                n = len(ts_arr)
                g30 = gate_signals[30]
                g60 = gate_signals[60]
                g90 = gate_signals[90]

                # Combinations
                combo_all3 = np.array([bool(g30[i]) and bool(g60[i]) and bool(g90[i]) for i in range(n)])
                combo_2of3 = np.array([
                    (int(bool(g30[i])) + int(bool(g60[i])) + int(bool(g90[i]))) >= 2
                    for i in range(n)
                ])
                combo_any1 = np.array([bool(g30[i]) or bool(g60[i]) or bool(g90[i]) for i in range(n)])
                # 30+60 only (skip 90d slow signal)
                combo_30_60 = np.array([bool(g30[i]) and bool(g60[i]) for i in range(n)])
                # 30+90 (fast + slow confirmation)
                combo_30_90 = np.array([bool(g30[i]) and bool(g90[i]) for i in range(n)])

                all_gates = {
                    "90d only (current)": g90,
                    "60d only": g60,
                    "30d only": g30,
                    "ALL 3 (30+60+90)": combo_all3,
                    "2 of 3": combo_2of3,
                    "30d + 60d": combo_30_60,
                    "30d + 90d": combo_30_90,
                    "ANY 1": combo_any1,
                }

            # ── Show transitions / details ──
            typer.echo(f"\n{'='*120}")
            gate_mode_str = "CYCLE INDICATOR" if gate_type == "cycle" else "MULTI-WINDOW"
            typer.echo(f"  {gate_mode_str} GATE ANALYSIS — {symbol}")
            typer.echo(f"{'='*120}")

            if gate_type != "cycle":
                focus_start = dt(2020, 11, 1, tzinfo=timezone.utc)
                focus_end = dt(2023, 6, 1, tzinfo=timezone.utc)

                typer.echo(f"\n  GATE TRANSITIONS DURING DRAWDOWN PERIOD (Nov 2020 - Jun 2023):")
                for w in windows:
                    typer.echo(f"\n    {w}d window:")
                    sig = gate_signals[w]
                    prev_state = None
                    on_start = None
                    for i in range(len(timestamps)):
                        if timestamps[i] < focus_start or timestamps[i] > focus_end:
                            continue
                        g = bool(sig[i])
                        if g != prev_state:
                            if g:
                                on_start = timestamps[i]
                                price = float(closes[i])
                                typer.echo(f"      ON  at {str(timestamps[i])[:10]}  BTC=${price:>10,.2f}")
                            else:
                                if on_start:
                                    dur = (timestamps[i] - on_start).total_seconds() / 86400
                                    price = float(closes[i])
                                    typer.echo(f"      OFF at {str(timestamps[i])[:10]}  BTC=${price:>10,.2f}  (ON for {dur:.0f}d)")
                                else:
                                    price = float(closes[i])
                                    typer.echo(f"      OFF at {str(timestamps[i])[:10]}  BTC=${price:>10,.2f}")
                                on_start = None
                            prev_state = g

                # ── Side-by-side state at key trade dates ──
                trade_dates = [
                    ("2021-03-30", 59258, "#15"),
                    ("2021-04-10", 60614, "#16"),
                    ("2021-09-02", 50082, "#17"),
                    ("2021-09-19", 48357, "#18"),
                    ("2021-11-03", 63275, "#20"),
                    ("2021-11-08", 63378, "#21"),
                    ("2023-01-30", 23750, "#22"),
                    ("2023-02-16", 24328, "#23"),
                ]

                typer.echo(f"\n  GATE STATE AT LOSING TRADE ENTRIES:")
                typer.echo(f"  {'Trade':>6s} {'Date':>12s} {'Price':>10s}  "
                           f"{'30d':>4s} {'60d':>4s} {'90d':>4s}  "
                           f"{'ALL3':>4s} {'2of3':>4s} {'30+60':>5s} {'30+90':>5s}")
                typer.echo(f"  {'-'*6} {'-'*12} {'-'*10}  "
                           f"{'-'*4} {'-'*4} {'-'*4}  "
                           f"{'-'*4} {'-'*4} {'-'*5} {'-'*5}")

                g30 = gate_signals[30]
                g60 = gate_signals[60]
                g90 = gate_signals[90]

                for date_str, price, label in trade_dates:
                    target = dt.fromisoformat(date_str).replace(tzinfo=timezone.utc)
                    # Find closest bar
                    best_i = 0
                    for i in range(len(timestamps)):
                        if timestamps[i] >= target:
                            best_i = i
                            break

                    s30 = "ON" if bool(g30[best_i]) else "off"
                    s60 = "ON" if bool(g60[best_i]) else "off"
                    s90 = "ON" if bool(g90[best_i]) else "off"
                    sa3 = "ON" if bool(all_gates.get("ALL 3 (30+60+90)", np.array([False]))[min(best_i, len(g30)-1)]) else "off"
                    s2o3 = "ON" if bool(all_gates.get("2 of 3", np.array([False]))[min(best_i, len(g30)-1)]) else "off"
                    s3060 = "ON" if bool(all_gates.get("30d + 60d", np.array([False]))[min(best_i, len(g30)-1)]) else "off"
                    s3090 = "ON" if bool(all_gates.get("30d + 90d", np.array([False]))[min(best_i, len(g30)-1)]) else "off"

                    typer.echo(
                        f"  {label:>6s} {date_str:>12s} ${price:>9,}  "
                        f"{s30:>4s} {s60:>4s} {s90:>4s}  "
                        f"{sa3:>4s} {s2o3:>4s} {s3060:>5s} {s3090:>5s}"
                    )

            # ── Full backtest with each gate combination ──
            typer.echo(f"\n  FULL BACKTEST — each gate combo + hybrid daily+{fine_label} + BB>0.85 + 5% stop")
            typer.echo(f"  {'='*105}")

            from ktb.analysis.momentum_strategies import resample_to_tf_ohlcv
            from ktb.analysis.trade_analyzer import (
                compute_tf_indicators,
                extract_deep_trades,
                test_stop_losses,
            )

            tf_data = resample_to_tf_ohlcv(
                ts_arr, opens, highs, lows, closes, volumes, fine_tf,
            )
            tf_indicators = compute_tf_indicators(tf_data)
            bb_filter = [("bb_position", ">", 0.85)]

            typer.echo(
                f"  {'Gate':>20s} {'Equity':>12s} {'Return':>8s} {'MaxDD':>7s} "
                f"{'Trades':>7s} {'Wins':>5s} {'Losses':>7s} {'WR':>6s} "
                f"{'Stopped':>8s} {'ON%':>5s}"
            )
            typer.echo(
                f"  {'-'*20} {'-'*12} {'-'*8} {'-'*7} "
                f"{'-'*7} {'-'*5} {'-'*7} {'-'*6} "
                f"{'-'*8} {'-'*5}"
            )

            for gate_name, gate_sig in all_gates.items():
                # Run deep trades with this gate
                trades = extract_deep_trades(
                    timestamps_5m=ts_arr, closes_5m=closes,
                    lows_5m=lows, highs_5m=highs,
                    gate_signal=gate_sig,
                    tf_indicators=tf_indicators, tf_data=tf_data,
                    filters=bb_filter,
                    fast_period=fast_ema, slow_period=slow_ema,
                    fine_tf_minutes=fine_tf,
                    warmup_bars=warmup_bars,
                )

                # Run 5% stop backtest
                stop_results = test_stop_losses(
                    timestamps_5m=ts_arr, closes_5m=closes,
                    lows_5m=lows, highs_5m=highs,
                    gate_signal=gate_sig,
                    tf_indicators=tf_indicators, tf_data=tf_data,
                    filters=bb_filter,
                    stop_levels=[5.0],
                    fast_period=fast_ema, slow_period=slow_ema,
                    fine_tf_minutes=fine_tf,
                    capital=capital, warmup_bars=warmup_bars,
                )

                sr = stop_results[0]
                n_wins = sum(1 for t in trades if t.is_win)
                n_losses = sum(1 for t in trades if not t.is_win)

                # Compute ON% (fraction of bars where gate is ON after warmup)
                on_bars = sum(1 for i in range(warmup_bars, n) if bool(gate_sig[i]))
                total_bars = n - warmup_bars
                on_pct = on_bars / total_bars * 100 if total_bars > 0 else 0

                typer.echo(
                    f"  {gate_name:>20s} "
                    f"${sr.final_equity:>11,.2f} {sr.total_return_pct:>+7.1f}% "
                    f"{sr.max_drawdown_pct:>6.1f}% "
                    f"{sr.total_trades:>7d} {n_wins:>5d} {n_losses:>7d} "
                    f"{sr.win_rate:>5.1f}% "
                    f"{sr.stopped_out:>8d} {on_pct:>4.0f}%"
                )

            # ── Show trades that are BLOCKED by each combination (EMA mode only) ──
            if gate_type != "cycle":
                typer.echo(f"\n  TRADES BLOCKED BY STRICTER GATES:")
                typer.echo(f"  (Trades that the 90d gate allows but combo gates block)")

                g90 = gate_signals[90]
                # Get 90d trades for reference
                trades_90d = extract_deep_trades(
                    timestamps_5m=ts_arr, closes_5m=closes,
                    lows_5m=lows, highs_5m=highs,
                    gate_signal=g90,
                    tf_indicators=tf_indicators, tf_data=tf_data,
                    filters=bb_filter,
                    fast_period=fast_ema, slow_period=slow_ema,
                    fine_tf_minutes=fine_tf,
                    warmup_bars=warmup_bars,
                )

                for combo_name, combo_sig in [
                    ("ALL 3 (30+60+90)", all_gates["ALL 3 (30+60+90)"]),
                    ("2 of 3", all_gates["2 of 3"]),
                    ("30d + 60d", all_gates["30d + 60d"]),
                ]:
                    combo_trades = extract_deep_trades(
                        timestamps_5m=ts_arr, closes_5m=closes,
                        lows_5m=lows, highs_5m=highs,
                        gate_signal=combo_sig,
                        tf_indicators=tf_indicators, tf_data=tf_data,
                        filters=bb_filter,
                        fast_period=fast_ema, slow_period=slow_ema,
                        fine_tf_minutes=fine_tf,
                        warmup_bars=warmup_bars,
                    )

                    combo_entry_dates = {t.entry_date[:10] for t in combo_trades}

                    blocked = []
                    for t in trades_90d:
                        entry_short = t.entry_date[:10]
                        if entry_short not in combo_entry_dates:
                            blocked.append(t)

                    wins_blocked = sum(1 for t in blocked if t.is_win)
                    losses_blocked = sum(1 for t in blocked if not t.is_win)
                    typer.echo(f"\n    {combo_name}: blocks {len(blocked)} trades "
                               f"({wins_blocked}W, {losses_blocked}L)")
                    if blocked:
                        for t in blocked:
                            wl = "W" if t.is_win else "L"
                            typer.echo(f"      {t.entry_date[:10]}  ${t.entry_price:>9,.2f}  "
                                       f"{t.return_pct:>+7.2f}%  {wl}")

            typer.echo(f"\n{'='*120}")

    asyncio.run(_run())


@app.command(name="trade-deep-dive")
def trade_deep_dive(
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2018-05-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    rolling_window: int = typer.Option(90, help="Rolling window in days"),
    check_freq: str = typer.Option("daily", help="Check frequency"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
    fast_ema: int = typer.Option(9, help="EMA fast period"),
    slow_ema: int = typer.Option(21, help="EMA slow period"),
    fine_tf: int = typer.Option(720, help="Fine TF minutes (720=12h)"),
    fg_threshold: float = typer.Option(0, help="Fear & Greed max for entry (0=disabled, e.g. 70)"),
    gate_type: str = typer.Option("ema", help="Gate type: ema or cycle"),
    cycle_indicator: str = typer.Option("rainbow_band", help="Cycle indicator name"),
    cycle_percentile: float = typer.Option(40.0, help="Percentile threshold"),
    cycle_direction: str = typer.Option("below", help="Direction: below or above"),
):
    """Deep analysis of every trade: intra-trade drawdown, MAE, stop loss testing.

    Shows each trade's worst dip from entry (MAE), peak profit, exit reason,
    and tests stop losses at 3%, 5%, 7%, 10% to find the optimal level.
    Uses BB>0.85 filter on the hybrid daily+12h strategy.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            fine_label = f"{fine_tf // 60}h" if fine_tf < 1440 else "daily"

            typer.echo(f"Strategy: Hybrid daily+{fine_label} EMA {fast_ema}/{slow_ema} + BB>0.85")

            typer.echo(f"Computing signals...")
            gate_signal, gate_label = await _get_gate_signal(
                gate_type=gate_type, ts_arr=ts_arr,
                opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
                signal_name=signal_name, rolling_window=rolling_window,
                check_freq=check_freq, threshold=threshold,
                cycle_indicator=cycle_indicator, cycle_percentile=cycle_percentile,
                cycle_direction=cycle_direction, session=session,
            )
            typer.echo(f"Gate: {gate_label}")

            from ktb.analysis.momentum_strategies import resample_to_tf_ohlcv
            from ktb.analysis.trade_analyzer import (
                compute_tf_indicators,
                extract_deep_trades,
                test_stop_losses,
            )

            tf_data = resample_to_tf_ohlcv(
                ts_arr, opens, highs, lows, closes, volumes, fine_tf,
            )
            tf_indicators = compute_tf_indicators(tf_data)

            bb_filter = [("bb_position", ">", 0.85)]

            # Fetch F&G data if threshold is set (from DB, auto-syncs from API)
            fg_data = None
            fg_max = None
            if fg_threshold > 0:
                from ktb.data.sentiment_store import SentimentStore

                typer.echo(f"Loading Fear & Greed Index (threshold < {fg_threshold:.0f})...")
                sentiment_store = SentimentStore(session)
                fg_data = await sentiment_store.get_fear_greed()
                fg_max = fg_threshold
                typer.echo(f"  Got {len(fg_data)} daily F&G values")

            # 1. Deep trades
            typer.echo(f"Extracting trades with intra-trade analysis...")
            trades = extract_deep_trades(
                timestamps_5m=ts_arr, closes_5m=closes,
                lows_5m=lows, highs_5m=highs,
                gate_signal=gate_signal,
                tf_indicators=tf_indicators, tf_data=tf_data,
                filters=bb_filter,
                fast_period=fast_ema, slow_period=slow_ema,
                fine_tf_minutes=fine_tf,
                warmup_bars=warmup_bars,
                daily_sentiment=fg_data,
                sentiment_max=fg_max,
            )

            wins = [t for t in trades if t.is_win]
            losses = [t for t in trades if not t.is_win]

            fg_label = f" + F&G<{fg_threshold:.0f}" if fg_data else ""
            typer.echo(f"\n{'='*130}")
            typer.echo(f"  TRADE DEEP DIVE — {symbol} — Hybrid daily+{fine_label} + BB>0.85{fg_label}")
            typer.echo(f"{'='*130}")

            typer.echo(f"\n  {len(trades)} trades: {len(wins)} wins, {len(losses)} losses")

            # Trade table with intra-trade stats
            typer.echo(
                f"\n  {'#':>3s} {'Entry':>12s} {'Exit':>12s} {'Entry$':>10s} "
                f"{'Return':>8s} {'Peak%':>7s} {'MAE%':>7s} {'MAEhrs':>7s} "
                f"{'Hold':>6s} {'Exit Reason':>14s} {'W/L':>3s}"
            )
            typer.echo(
                f"  {'-'*3} {'-'*12} {'-'*12} {'-'*10} "
                f"{'-'*8} {'-'*7} {'-'*7} {'-'*7} "
                f"{'-'*6} {'-'*14} {'-'*3}"
            )
            for t in trades:
                wl = "W" if t.is_win else "L"
                entry_short = t.entry_date[:10] if len(t.entry_date) > 10 else t.entry_date
                exit_short = t.exit_date[:10] if len(t.exit_date) > 10 else t.exit_date
                hold_hrs = t.holding_bars * 5 / 60
                typer.echo(
                    f"  {t.trade_num:>3d} {entry_short:>12s} {exit_short:>12s} "
                    f"${t.entry_price:>9,.2f} "
                    f"{t.return_pct:>+7.2f}% {t.peak_profit_pct:>+6.2f}% {t.mae_pct:>+6.2f}% "
                    f"{t.hours_to_mae:>6.1f}h "
                    f"{hold_hrs:>5.0f}h {t.exit_reason:>14s} {wl:>3s}"
                )

            # MAE statistics
            win_maes = [t.mae_pct for t in wins]
            loss_maes = [t.mae_pct for t in losses]
            typer.echo(f"\n  MAE (Maximum Adverse Excursion) Statistics:")
            typer.echo(f"    Winners: avg MAE {np.mean(win_maes):+.2f}%, "
                       f"worst {min(win_maes):+.2f}%, "
                       f"best {max(win_maes):+.2f}%")
            typer.echo(f"    Losers:  avg MAE {np.mean(loss_maes):+.2f}%, "
                       f"worst {min(loss_maes):+.2f}%, "
                       f"best {max(loss_maes):+.2f}%")

            # How many winners would survive various stop levels?
            typer.echo(f"\n  Winners surviving stop loss (MAE > -stop%):")
            for sl in [3, 5, 7, 10, 15]:
                surviving = sum(1 for t in wins if t.mae_pct > -sl)
                typer.echo(f"    {sl:>2d}% stop: {surviving}/{len(wins)} winners survive "
                           f"({surviving/len(wins)*100:.0f}%)")

            typer.echo(f"\n  Losers that would be cut by stop loss (MAE <= -stop%):")
            for sl in [3, 5, 7, 10, 15]:
                cut = sum(1 for t in losses if t.mae_pct <= -sl)
                typer.echo(f"    {sl:>2d}% stop: {cut}/{len(losses)} losers cut "
                           f"({cut/len(losses)*100:.0f}%)")

            # Key indicators at entry for losers
            typer.echo(f"\n  Losing Trade Entry Indicators (key values):")
            typer.echo(
                f"  {'#':>3s} {'Return':>8s} {'MAE%':>7s} "
                f"{'ADX':>6s} {'RSI':>6s} {'BB_pos':>6s} {'DI_sp':>6s} "
                f"{'Stoch':>6s} {'ROC':>6s} {'ATR%':>6s} {'VolR':>6s}"
            )
            typer.echo(
                f"  {'-'*3} {'-'*8} {'-'*7} "
                f"{'-'*6} {'-'*6} {'-'*6} {'-'*6} "
                f"{'-'*6} {'-'*6} {'-'*6} {'-'*6}"
            )
            for t in losses:
                ki = t.key_indicators
                typer.echo(
                    f"  {t.trade_num:>3d} {t.return_pct:>+7.2f}% {t.mae_pct:>+6.2f}% "
                    f"{ki.get('adx', float('nan')):>6.1f} "
                    f"{ki.get('rsi', float('nan')):>6.1f} "
                    f"{ki.get('bb_position', float('nan')):>6.2f} "
                    f"{ki.get('di_spread', float('nan')):>6.1f} "
                    f"{ki.get('stoch_k', float('nan')):>6.1f} "
                    f"{ki.get('roc', float('nan')):>6.1f} "
                    f"{ki.get('atr_pct', float('nan')):>6.3f} "
                    f"{ki.get('volume_ratio', float('nan')):>6.2f}"
                )

            # 2. Stop loss backtest
            typer.echo(f"\n  Stop Loss Backtest (full equity simulation):")
            stop_results = test_stop_losses(
                timestamps_5m=ts_arr, closes_5m=closes,
                lows_5m=lows, highs_5m=highs,
                gate_signal=gate_signal,
                tf_indicators=tf_indicators, tf_data=tf_data,
                filters=bb_filter,
                stop_levels=[3.0, 5.0, 7.0, 10.0, 15.0],
                fast_period=fast_ema, slow_period=slow_ema,
                fine_tf_minutes=fine_tf,
                capital=capital, warmup_bars=warmup_bars,
                daily_sentiment=fg_data,
                sentiment_max=fg_max,
            )

            typer.echo(
                f"  {'Stop%':>6s} {'Equity':>10s} {'Return':>8s} "
                f"{'MaxDD':>7s} {'Trades':>7s} {'Stopped':>8s} {'WR':>6s} {'Fees':>8s}"
            )
            typer.echo(
                f"  {'-'*6} {'-'*10} {'-'*8} "
                f"{'-'*7} {'-'*7} {'-'*8} {'-'*6} {'-'*8}"
            )

            # No-stop baseline
            from ktb.analysis.momentum_strategies import run_filtered_hybrid, _resample_to_tf
            n_ts = len(ts_arr)
            fine_keys_bl, fine_groups_bl, _, _ = _resample_to_tf(ts_arr, closes, fine_tf)
            bar_fine_key_bl: list[str | None] = [None] * n_ts
            for key, indices in fine_groups_bl.items():
                for idx in indices:
                    bar_fine_key_bl[idx] = key
            baseline = run_filtered_hybrid(
                timestamps_5m=ts_arr, closes_5m=closes,
                gate_signal=gate_signal,
                tf_indicators=tf_indicators,
                tf_key_to_idx=tf_data.tf_key_to_idx,
                bar_fine_key=bar_fine_key_bl,
                filters=bb_filter,
                fast_period=fast_ema, slow_period=slow_ema,
                fine_tf_minutes=fine_tf,
                capital=capital, warmup_bars=warmup_bars,
            )
            typer.echo(
                f"  {'none':>6s} "
                f"${baseline.final_equity:>9,.2f} {baseline.total_return_pct:>+7.1f}% "
                f"{baseline.max_drawdown_pct:>6.1f}% {baseline.num_trades:>7d} "
                f"{'0':>8s} {baseline.win_rate:>5.1f}% ${baseline.total_fees:>7,.2f}"
            )

            for sr in stop_results:
                typer.echo(
                    f"  {sr.stop_pct:>5.0f}% "
                    f"${sr.final_equity:>9,.2f} {sr.total_return_pct:>+7.1f}% "
                    f"{sr.max_drawdown_pct:>6.1f}% {sr.total_trades:>7d} "
                    f"{sr.stopped_out:>8d} {sr.win_rate:>5.1f}% "
                    f"${'—':>7s}"
                )

            typer.echo(f"\n{'='*130}")

    asyncio.run(_run())


@app.command(name="atr-stops")
def atr_stops(
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2018-05-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    rolling_window: int = typer.Option(90, help="Rolling window in days"),
    check_freq: str = typer.Option("daily", help="Check frequency"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
    fast_ema: int = typer.Option(9, help="EMA fast period"),
    slow_ema: int = typer.Option(21, help="EMA slow period"),
    fine_tf: int = typer.Option(720, help="Fine TF minutes (720=12h)"),
    gate_type: str = typer.Option("ema", help="Gate type: ema or cycle"),
    cycle_indicator: str = typer.Option("rainbow_band", help="Cycle indicator name"),
    cycle_percentile: float = typer.Option(40.0, help="Percentile threshold"),
    cycle_direction: str = typer.Option("below", help="Direction: below or above"),
):
    """Test ATR-based stop losses (1.5x, 2.0x, 2.5x, 3.0x) on hybrid+BB strategy.

    Stop = entry_price - (N * ATR at entry). Adapts to each asset's volatility.
    Also runs fixed 5% stop for comparison.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            fine_label = f"{fine_tf // 60}h" if fine_tf < 1440 else "daily"

            typer.echo(f"Strategy: Hybrid daily+{fine_label} EMA {fast_ema}/{slow_ema} + BB>0.85")

            typer.echo("Computing signals...")
            gate_signal, gate_label = await _get_gate_signal(
                gate_type=gate_type, ts_arr=ts_arr,
                opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
                signal_name=signal_name, rolling_window=rolling_window,
                check_freq=check_freq, threshold=threshold,
                cycle_indicator=cycle_indicator, cycle_percentile=cycle_percentile,
                cycle_direction=cycle_direction, session=session,
            )
            typer.echo(f"Gate: {gate_label}")

            from ktb.analysis.momentum_strategies import (
                _resample_to_tf,
                resample_to_tf_ohlcv,
                run_filtered_hybrid,
            )
            from ktb.analysis.trade_analyzer import (
                compute_tf_indicators,
                test_atr_stops,
                test_stop_losses,
            )

            tf_data = resample_to_tf_ohlcv(
                ts_arr, opens, highs, lows, closes, volumes, fine_tf,
            )
            tf_indicators = compute_tf_indicators(tf_data)

            bb_filter = [("bb_position", ">", 0.85)]

            # ATR-based stops
            typer.echo("Testing ATR-based stop losses...")
            atr_results = test_atr_stops(
                timestamps_5m=ts_arr, closes_5m=closes,
                lows_5m=lows, highs_5m=highs,
                gate_signal=gate_signal,
                tf_indicators=tf_indicators, tf_data=tf_data,
                filters=bb_filter,
                atr_multipliers=[1.5, 2.0, 2.5, 3.0],
                fast_period=fast_ema, slow_period=slow_ema,
                fine_tf_minutes=fine_tf,
                capital=capital, warmup_bars=warmup_bars,
            )

            # Fixed 5% stop for comparison
            typer.echo("Testing fixed 5% stop for comparison...")
            fixed_results = test_stop_losses(
                timestamps_5m=ts_arr, closes_5m=closes,
                lows_5m=lows, highs_5m=highs,
                gate_signal=gate_signal,
                tf_indicators=tf_indicators, tf_data=tf_data,
                filters=bb_filter,
                stop_levels=[5.0],
                fast_period=fast_ema, slow_period=slow_ema,
                fine_tf_minutes=fine_tf,
                capital=capital, warmup_bars=warmup_bars,
            )

            # No-stop baseline
            n_ts = len(ts_arr)
            fine_keys_bl, fine_groups_bl, _, _ = _resample_to_tf(ts_arr, closes, fine_tf)
            bar_fine_key_bl: list[str | None] = [None] * n_ts
            for key, indices in fine_groups_bl.items():
                for idx in indices:
                    bar_fine_key_bl[idx] = key
            baseline = run_filtered_hybrid(
                timestamps_5m=ts_arr, closes_5m=closes,
                gate_signal=gate_signal,
                tf_indicators=tf_indicators,
                tf_key_to_idx=tf_data.tf_key_to_idx,
                bar_fine_key=bar_fine_key_bl,
                filters=bb_filter,
                fast_period=fast_ema, slow_period=slow_ema,
                fine_tf_minutes=fine_tf,
                capital=capital, warmup_bars=warmup_bars,
            )

            # Print results
            typer.echo(f"\n{'='*105}")
            typer.echo(f"  ATR-BASED STOP LOSS TEST — {symbol} — Hybrid daily+{fine_label} + BB>0.85")
            typer.echo(f"{'='*105}")

            typer.echo(
                f"\n  {'Stop Type':>22s} {'Equity':>10s} {'Return':>8s} "
                f"{'MaxDD':>7s} {'Trades':>7s} {'Stopped':>8s} {'WR':>6s} {'AvgStop%':>9s}"
            )
            typer.echo(
                f"  {'-'*22} {'-'*10} {'-'*8} "
                f"{'-'*7} {'-'*7} {'-'*8} {'-'*6} {'-'*9}"
            )

            # No stop
            typer.echo(
                f"  {'No stop':>22s} "
                f"${baseline.final_equity:>9,.2f} {baseline.total_return_pct:>+7.1f}% "
                f"{baseline.max_drawdown_pct:>6.1f}% {baseline.num_trades:>7d} "
                f"{'0':>8s} {baseline.win_rate:>5.1f}% {'—':>9s}"
            )

            # Fixed 5%
            for fr in fixed_results:
                typer.echo(
                    f"  {'Fixed 5%':>22s} "
                    f"${fr.final_equity:>9,.2f} {fr.total_return_pct:>+7.1f}% "
                    f"{fr.max_drawdown_pct:>6.1f}% {fr.total_trades:>7d} "
                    f"{fr.stopped_out:>8d} {fr.win_rate:>5.1f}% {'5.00':>9s}"
                )

            # ATR stops
            for ar in atr_results:
                label = f"ATR x{ar.atr_multiplier:.1f}"
                typer.echo(
                    f"  {label:>22s} "
                    f"${ar.final_equity:>9,.2f} {ar.total_return_pct:>+7.1f}% "
                    f"{ar.max_drawdown_pct:>6.1f}% {ar.total_trades:>7d} "
                    f"{ar.stopped_out:>8d} {ar.win_rate:>5.1f}% "
                    f"{ar.avg_stop_pct:>8.2f}%"
                )

            typer.echo(f"\n  AvgStop% = average stop distance as % of entry price across all trades")
            typer.echo(f"\n{'='*105}")

    asyncio.run(_run())


@app.command(name="trade-indicators")
def trade_indicators(
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2018-05-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    rolling_window: int = typer.Option(90, help="Rolling window in days"),
    check_freq: str = typer.Option("daily", help="Check frequency"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
    fast_ema: int = typer.Option(9, help="EMA fast period"),
    slow_ema: int = typer.Option(21, help="EMA slow period"),
    fine_tf: int = typer.Option(720, help="Fine TF minutes (720=12h)"),
    csv_path: str = typer.Option("", help="Export full indicator data to CSV"),
    fg_threshold: float = typer.Option(0, help="Fear & Greed max for entry (0=disabled, e.g. 70)"),
    gate_type: str = typer.Option("ema", help="Gate type: ema or cycle"),
    cycle_indicator: str = typer.Option("rainbow_band", help="Cycle indicator name"),
    cycle_percentile: float = typer.Option(40.0, help="Percentile threshold"),
    cycle_direction: str = typer.Option("below", help="Direction: below or above"),
):
    """All trades with full 30 indicators at entry AND exit + signal strength.

    Shows signal strength, key metrics per trade, and optionally exports
    a CSV with all 30 indicators at both entry and exit for deep analysis.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            fine_label = f"{fine_tf // 60}h" if fine_tf < 1440 else "daily"

            typer.echo(f"Computing signals for {symbol}...")
            gate_signal, gate_label = await _get_gate_signal(
                gate_type=gate_type, ts_arr=ts_arr,
                opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
                signal_name=signal_name, rolling_window=rolling_window,
                check_freq=check_freq, threshold=threshold,
                cycle_indicator=cycle_indicator, cycle_percentile=cycle_percentile,
                cycle_direction=cycle_direction, session=session,
            )
            typer.echo(f"Gate: {gate_label}")

            from ktb.analysis.momentum_strategies import resample_to_tf_ohlcv
            from ktb.analysis.trade_analyzer import (
                INDICATOR_NAMES,
                compute_tf_indicators,
                extract_deep_trades,
            )

            tf_data = resample_to_tf_ohlcv(
                ts_arr, opens, highs, lows, closes, volumes, fine_tf,
            )
            tf_indicators = compute_tf_indicators(tf_data)

            bb_filter = [("bb_position", ">", 0.85)]

            # Fetch F&G data if threshold is set (from DB, auto-syncs from API)
            fg_data = None
            fg_max = None
            if fg_threshold > 0:
                from ktb.data.sentiment_store import SentimentStore

                typer.echo(f"Loading Fear & Greed Index (threshold < {fg_threshold:.0f})...")
                sentiment_store = SentimentStore(session)
                fg_data = await sentiment_store.get_fear_greed()
                fg_max = fg_threshold
                typer.echo(f"  Got {len(fg_data)} daily F&G values")

            typer.echo(f"Extracting trades with full indicator snapshots...")
            trades = extract_deep_trades(
                timestamps_5m=ts_arr, closes_5m=closes,
                lows_5m=lows, highs_5m=highs,
                gate_signal=gate_signal,
                tf_indicators=tf_indicators, tf_data=tf_data,
                filters=bb_filter,
                fast_period=fast_ema, slow_period=slow_ema,
                fine_tf_minutes=fine_tf,
                warmup_bars=warmup_bars,
                daily_sentiment=fg_data,
                sentiment_max=fg_max,
            )

            wins = [t for t in trades if t.is_win]
            losses = [t for t in trades if not t.is_win]

            # ── Summary table with signal strength ──
            typer.echo(f"\n{'='*120}")
            typer.echo(f"  TRADE INDICATORS — {symbol} — Hybrid daily+{fine_label} + BB>0.85")
            typer.echo(f"{'='*120}")
            typer.echo(f"  {len(trades)} trades: {len(wins)} wins, {len(losses)} losses")

            typer.echo(
                f"\n  {'#':>3s} {'Entry':>12s} {'Exit':>12s} {'Entry$':>10s} "
                f"{'Return':>8s} {'Sig%':>5s} {'MAE%':>7s} {'W/L':>3s} "
                f"{'ADX':>5s} {'RSI':>5s} {'BB':>5s} {'DI':>5s} "
                f"{'MACD':>6s} {'StK':>5s} {'ROC':>5s} {'ExitRsn':>12s}"
            )
            typer.echo(
                f"  {'-'*3} {'-'*12} {'-'*12} {'-'*10} "
                f"{'-'*8} {'-'*5} {'-'*7} {'-'*3} "
                f"{'-'*5} {'-'*5} {'-'*5} {'-'*5} "
                f"{'-'*6} {'-'*5} {'-'*5} {'-'*12}"
            )

            for t in trades:
                wl = "W" if t.is_win else "L"
                entry_short = t.entry_date[:10] if len(t.entry_date) > 10 else t.entry_date
                exit_short = t.exit_date[:10] if len(t.exit_date) > 10 else t.exit_date
                ei = t.all_entry_indicators
                sig_pct = t.signal_strength * 100
                typer.echo(
                    f"  {t.trade_num:>3d} {entry_short:>12s} {exit_short:>12s} "
                    f"${t.entry_price:>9,.2f} "
                    f"{t.return_pct:>+7.2f}% {sig_pct:>4.0f}% {t.mae_pct:>+6.2f}% {wl:>3s} "
                    f"{ei.get('adx', float('nan')):>5.1f} "
                    f"{ei.get('rsi', float('nan')):>5.1f} "
                    f"{ei.get('bb_position', float('nan')):>5.2f} "
                    f"{ei.get('di_spread', float('nan')):>5.1f} "
                    f"{ei.get('macd_hist', float('nan')):>6.1f} "
                    f"{ei.get('stoch_k', float('nan')):>5.1f} "
                    f"{ei.get('roc', float('nan')):>5.2f} "
                    f"{t.exit_reason:>12s}"
                )

            # ── Signal strength analysis ──
            win_strengths = [t.signal_strength for t in wins]
            loss_strengths = [t.signal_strength for t in losses]
            typer.echo(f"\n  SIGNAL STRENGTH ANALYSIS:")
            typer.echo(f"    Winners:  avg {np.mean(win_strengths)*100:.1f}%, "
                       f"min {min(win_strengths)*100:.0f}%, max {max(win_strengths)*100:.0f}%")
            typer.echo(f"    Losers:   avg {np.mean(loss_strengths)*100:.1f}%, "
                       f"min {min(loss_strengths)*100:.0f}%, max {max(loss_strengths)*100:.0f}%")

            # Strength bins
            typer.echo(f"\n  Signal Strength Distribution:")
            for lo_pct, hi_pct in [(0, 36), (36, 55), (55, 73), (73, 100)]:
                lo_f = lo_pct / 100
                hi_f = hi_pct / 100
                bin_trades = [t for t in trades if lo_f <= t.signal_strength < hi_f]
                bin_wins = sum(1 for t in bin_trades if t.is_win)
                wr = (bin_wins / len(bin_trades) * 100) if bin_trades else 0
                avg_ret = np.mean([t.return_pct for t in bin_trades]) if bin_trades else 0
                typer.echo(f"    {lo_pct:>3d}-{hi_pct:<3d}%: {len(bin_trades):>3d} trades, "
                           f"{bin_wins:>2d}W {len(bin_trades)-bin_wins:>2d}L, "
                           f"WR={wr:.0f}%, avg ret={avg_ret:+.2f}%")

            # ── Entry vs Exit indicator comparison (averaged) ──
            typer.echo(f"\n  ENTRY vs EXIT INDICATORS (averages across all trades):")
            typer.echo(f"  {'Indicator':>20s} {'Entry(W)':>10s} {'Entry(L)':>10s} "
                       f"{'Exit(W)':>10s} {'Exit(L)':>10s} {'Delta(W)':>10s} {'Delta(L)':>10s}")
            typer.echo(f"  {'-'*20} {'-'*10} {'-'*10} {'-'*10} {'-'*10} {'-'*10} {'-'*10}")

            for ind_name in INDICATOR_NAMES:
                w_entry = [t.all_entry_indicators.get(ind_name, np.nan) for t in wins]
                w_exit = [t.all_exit_indicators.get(ind_name, np.nan) for t in wins]
                l_entry = [t.all_entry_indicators.get(ind_name, np.nan) for t in losses]
                l_exit = [t.all_exit_indicators.get(ind_name, np.nan) for t in losses]

                w_entry_v = [v for v in w_entry if not np.isnan(v)]
                w_exit_v = [v for v in w_exit if not np.isnan(v)]
                l_entry_v = [v for v in l_entry if not np.isnan(v)]
                l_exit_v = [v for v in l_exit if not np.isnan(v)]

                we = np.mean(w_entry_v) if w_entry_v else np.nan
                wx = np.mean(w_exit_v) if w_exit_v else np.nan
                le = np.mean(l_entry_v) if l_entry_v else np.nan
                lx = np.mean(l_exit_v) if l_exit_v else np.nan

                wd = wx - we if not (np.isnan(wx) or np.isnan(we)) else np.nan
                ld = lx - le if not (np.isnan(lx) or np.isnan(le)) else np.nan

                def _fmt(v: float) -> str:
                    if np.isnan(v):
                        return "—"
                    if abs(v) > 1000:
                        return f"{v:>10,.0f}"
                    elif abs(v) > 10:
                        return f"{v:>10.2f}"
                    elif abs(v) > 0.1:
                        return f"{v:>10.4f}"
                    else:
                        return f"{v:>10.6f}"

                typer.echo(
                    f"  {ind_name:>20s} {_fmt(we):>10s} {_fmt(le):>10s} "
                    f"{_fmt(wx):>10s} {_fmt(lx):>10s} "
                    f"{_fmt(wd):>10s} {_fmt(ld):>10s}"
                )

            # ── CSV export ──
            if csv_path:
                import csv
                rows = []
                header = (
                    ["trade_num", "entry_date", "exit_date", "entry_price",
                     "exit_price", "return_pct", "is_win", "signal_strength",
                     "mae_pct", "peak_profit_pct", "holding_hrs", "exit_reason"]
                    + [f"entry_{n}" for n in INDICATOR_NAMES]
                    + [f"exit_{n}" for n in INDICATOR_NAMES]
                )
                for t in trades:
                    row = [
                        t.trade_num, t.entry_date, t.exit_date,
                        t.entry_price, t.exit_price, t.return_pct,
                        1 if t.is_win else 0, t.signal_strength,
                        t.mae_pct, t.peak_profit_pct,
                        round(t.holding_bars * 5 / 60, 1), t.exit_reason,
                    ]
                    for n in INDICATOR_NAMES:
                        row.append(t.all_entry_indicators.get(n, ""))
                    for n in INDICATOR_NAMES:
                        row.append(t.all_exit_indicators.get(n, ""))
                    rows.append(row)

                with open(csv_path, "w", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(header)
                    writer.writerows(rows)
                typer.echo(f"\n  Exported {len(trades)} trades × {len(INDICATOR_NAMES)*2 + 12} columns to {csv_path}")

            typer.echo(f"\n{'='*120}")

    asyncio.run(_run())


@app.command(name="trade-analysis")
def trade_analysis(
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2018-05-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    rolling_window: int = typer.Option(90, help="Rolling window in days"),
    check_freq: str = typer.Option("daily", help="Check frequency: daily/weekly/monthly"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
    fast_ema: int = typer.Option(9, help="EMA crossover fast period"),
    slow_ema: int = typer.Option(21, help="EMA crossover slow period"),
    fine_tf: int = typer.Option(720, help="Fine timeframe in minutes (720=12h)"),
    top_n: int = typer.Option(15, help="Number of top filters to show"),
    gate_type: str = typer.Option("ema", help="Gate type: ema or cycle"),
    cycle_indicator: str = typer.Option("rainbow_band", help="Cycle indicator name"),
    cycle_percentile: float = typer.Option(40.0, help="Percentile threshold"),
    cycle_direction: str = typer.Option("below", help="Direction: below or above"),
):
    """Analyze hybrid EMA crossover trades with 30 indicators at 12h level.

    Extracts all trades from the hybrid strategy, snapshots 30 indicators
    at entry, and finds which indicators best separate winners from losers.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            measure_bars = len(ts_arr) - warmup_bars
            fine_label = f"{fine_tf // 60}h" if fine_tf < 1440 else "daily"

            typer.echo(f"Data: {measure_bars:,} bars ({timeframe}), warmup: {warmup_bars:,} bars")
            typer.echo(f"Period: {timestamps[warmup_bars]} to {timestamps[-1]}")
            typer.echo(f"Strategy: Hybrid daily+{fine_label} EMA {fast_ema}/{slow_ema}")
            typer.echo(f"Indicator timeframe: {fine_label}")

            # 1. Compute gate signal
            typer.echo(f"\nComputing gating signal...")
            gate_signal, gate_label = await _get_gate_signal(
                gate_type=gate_type, ts_arr=ts_arr,
                opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
                signal_name=signal_name, rolling_window=rolling_window,
                check_freq=check_freq, threshold=threshold,
                cycle_indicator=cycle_indicator, cycle_percentile=cycle_percentile,
                cycle_direction=cycle_direction, session=session,
            )
            typer.echo(f"Gate: {gate_label}")

            # 2. Resample to fine TF for indicator computation
            from ktb.analysis.momentum_strategies import resample_to_tf_ohlcv
            from ktb.analysis.trade_analyzer import (
                compute_tf_indicators,
                extract_hybrid_trades,
                find_trade_filters,
            )

            typer.echo(f"Resampling to {fine_label} OHLCV...")
            tf_data = resample_to_tf_ohlcv(
                ts_arr, opens, highs, lows, closes, volumes, fine_tf,
            )
            typer.echo(f"  {len(tf_data.tf_keys):,} {fine_label} bars")

            # 3. Compute all 30 indicators at fine TF level
            typer.echo(f"Computing 30 indicators at {fine_label} level...")
            tf_indicators = compute_tf_indicators(tf_data)
            typer.echo(f"  {len(tf_indicators)} indicators computed")

            # 4. Extract trades with indicator snapshots
            typer.echo(f"Extracting hybrid trades...")
            trades = extract_hybrid_trades(
                timestamps_5m=ts_arr, closes_5m=closes,
                gate_signal=gate_signal,
                tf_indicators=tf_indicators, tf_data=tf_data,
                fast_period=fast_ema, slow_period=slow_ema,
                fine_tf_minutes=fine_tf,
                warmup_bars=warmup_bars,
            )
            typer.echo(f"  {len(trades)} trades extracted")

            # 5. Find filters
            typer.echo(f"Analyzing win/loss indicator patterns...")
            analysis = find_trade_filters(trades, symbol=symbol)

            # ── Print results ──
            typer.echo(f"\n{'='*95}")
            typer.echo(f"  TRADE ANALYSIS — {symbol} — Hybrid daily+{fine_label} EMA {fast_ema}/{slow_ema}")
            typer.echo(f"{'='*95}")

            typer.echo(f"\n  Overview:")
            typer.echo(f"    Total trades: {analysis.total_trades}")
            typer.echo(f"    Wins: {analysis.wins}  |  Losses: {analysis.losses}  "
                       f"|  Win rate: {analysis.wins/analysis.total_trades*100:.1f}%")
            typer.echo(f"    Avg win: {analysis.avg_win_pct:+.2f}%  |  Avg loss: {analysis.avg_loss_pct:+.2f}%")
            typer.echo(f"    Biggest win: {analysis.biggest_win_pct:+.2f}%  "
                       f"|  Biggest loss: {analysis.biggest_loss_pct:+.2f}%")

            # Trade list
            typer.echo(f"\n  {'#':>3s} {'Entry':>12s} {'Exit':>12s} {'Entry$':>10s} "
                       f"{'Exit$':>10s} {'Return':>8s} {'Hold':>5s} {'W/L':>3s}")
            typer.echo(f"  {'-'*3} {'-'*12} {'-'*12} {'-'*10} {'-'*10} {'-'*8} {'-'*5} {'-'*3}")
            for t in trades:
                wl = "W" if t.is_win else "L"
                entry_short = t.entry_date[:10] if len(t.entry_date) > 10 else t.entry_date
                exit_short = t.exit_date[:10] if len(t.exit_date) > 10 else t.exit_date
                typer.echo(
                    f"  {t.trade_num:>3d} {entry_short:>12s} {exit_short:>12s} "
                    f"${t.entry_price:>9,.2f} ${t.exit_price:>9,.2f} "
                    f"{t.return_pct:>+7.2f}% {t.holding_periods:>5d} {wl:>3s}"
                )

            # Win vs Loss indicator means
            typer.echo(f"\n  Indicator Means — Winners vs Losers:")
            typer.echo(f"  {'Indicator':>20s} {'Win Mean':>12s} {'Loss Mean':>12s} {'Delta':>12s} {'Signal':>8s}")
            typer.echo(f"  {'-'*20} {'-'*12} {'-'*12} {'-'*12} {'-'*8}")

            from ktb.analysis.trade_analyzer import INDICATOR_NAMES
            for ind_name in INDICATOR_NAMES:
                win_vals = [t.indicators.get(ind_name, np.nan) for t in trades if t.is_win]
                loss_vals = [t.indicators.get(ind_name, np.nan) for t in trades if not t.is_win]
                win_vals = [v for v in win_vals if not np.isnan(v)]
                loss_vals = [v for v in loss_vals if not np.isnan(v)]
                if len(win_vals) < 2 or len(loss_vals) < 2:
                    continue
                wm = np.mean(win_vals)
                lm = np.mean(loss_vals)
                delta = wm - lm
                # Direction hint
                if abs(delta) < 1e-10:
                    sig = "~"
                elif delta > 0:
                    sig = "W > L"
                else:
                    sig = "L > W"
                typer.echo(
                    f"  {ind_name:>20s} {wm:>12.4f} {lm:>12.4f} {delta:>+12.4f} {sig:>8s}"
                )

            # Top single filters
            typer.echo(f"\n  Top {min(top_n, len(analysis.single_filters))} Single-Indicator Filters "
                       f"(keep >=60% wins, max losses removed):")
            typer.echo(f"  {'Indicator':>20s} {'Rule':>8s} {'Thresh':>12s} "
                       f"{'Taken':>6s} {'Wins':>5s} {'LossRm':>7s} {'WR%':>6s} {'SumRet':>10s}")
            typer.echo(f"  {'-'*20} {'-'*8} {'-'*12} {'-'*6} {'-'*5} {'-'*7} {'-'*6} {'-'*10}")
            for f in analysis.single_filters[:top_n]:
                typer.echo(
                    f"  {f.indicator:>20s} {f.operator:>8s} {f.threshold:>12.6f} "
                    f"{f.trades_taken:>6d} {f.wins_kept:>5d} {f.losses_removed:>7d} "
                    f"{f.win_rate_filtered:>5.1f}% {f.return_if_filtered:>+9.2f}%"
                )

            # Best combo
            if analysis.best_combo:
                typer.echo(f"\n  Best 2-Rule Combo:")
                for f in analysis.best_combo:
                    typer.echo(f"    {f.indicator} {f.operator} {f.threshold:.6f}")
                typer.echo(f"    → Trades: {analysis.combo_trades_taken}, "
                           f"Wins kept: {analysis.combo_wins_kept}, "
                           f"Losses removed: {analysis.combo_losses_removed}/{analysis.losses}, "
                           f"WR: {analysis.combo_win_rate:.1f}%, "
                           f"Sum return: {analysis.combo_return:+.2f}%")

            typer.echo(f"\n{'='*95}")

    asyncio.run(_run())


@app.command(name="ema-hybrid")
def ema_hybrid(
    symbol: str = typer.Option("BTC/USDT", help="Trading pair"),
    timeframe: str = typer.Option("5m", help="Candle timeframe in DB"),
    start_date: str = typer.Option("2018-05-01", help="Start date YYYY-MM-DD"),
    end_date: str = typer.Option("2026-01-31", help="End date YYYY-MM-DD"),
    capital: float = typer.Option(1200.0, help="Capital in USDT"),
    signal_name: str = typer.Option("ema_spread", help="Signal: ema_spread or ema200_dist"),
    rolling_window: int = typer.Option(90, help="Rolling window in days"),
    check_freq: str = typer.Option("daily", help="Check frequency: daily/weekly/monthly"),
    threshold: float = typer.Option(-0.000017, help="Signal threshold"),
    fast_ema: int = typer.Option(9, help="EMA crossover fast period"),
    slow_ema: int = typer.Option(21, help="EMA crossover slow period"),
    gate_type: str = typer.Option("ema", help="Gate type: ema or cycle"),
    cycle_indicator: str = typer.Option("rainbow_band", help="Cycle indicator name"),
    cycle_percentile: float = typer.Option(40.0, help="Percentile threshold"),
    cycle_direction: str = typer.Option("below", help="Direction: below or above"),
):
    """Hybrid EMA crossover: daily direction + sub-TF timing.

    Entry: BOTH daily AND fine-TF EMA must be bullish.
    Exit: EITHER fine-TF OR daily goes bearish (fast exit).
    Re-entry: fine-TF recovers while daily still bullish.

    Compares hybrid at 4h/8h/12h against pure daily and pure sub-TF.
    """
    import asyncio
    from datetime import datetime as dt
    from datetime import timedelta, timezone

    import numpy as np

    from ktb.data.schemas import Timeframe

    tf = Timeframe(timeframe)
    start = dt.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = dt.fromisoformat(end_date).replace(tzinfo=timezone.utc)

    async def _run():
        from ktb.data.candle_store import CandleStore
        from ktb.models.base import async_session_factory

        async with async_session_factory() as session:
            store = CandleStore(session)

            warmup_start = start - timedelta(days=250)
            candles = await store.get_candles(symbol, tf, warmup_start, end)
            if not candles:
                typer.echo("No candle data found. Run 'ktb fetch-data' first.")
                raise typer.Exit(code=1)

            timestamps = [c.timestamp for c in candles]
            opens = np.array([c.open for c in candles], dtype=np.float64)
            highs = np.array([c.high for c in candles], dtype=np.float64)
            lows = np.array([c.low for c in candles], dtype=np.float64)
            closes = np.array([c.close for c in candles], dtype=np.float64)
            volumes = np.array([c.volume for c in candles], dtype=np.float64)

            warmup_bars = 0
            for i, ts in enumerate(timestamps):
                if ts >= start:
                    warmup_bars = i
                    break

            ts_arr = np.array(timestamps)
            measure_bars = len(ts_arr) - warmup_bars

            typer.echo(f"Data: {measure_bars:,} bars ({timeframe}), warmup: {warmup_bars:,} bars")
            typer.echo(f"Period: {timestamps[warmup_bars]} to {timestamps[-1]}")
            typer.echo(f"Capital: ${capital:,.0f}")
            typer.echo(f"EMA: {fast_ema}/{slow_ema}")

            from ktb.analysis.ema_gated_backtest import run_buy_sell_backtest

            typer.echo(f"\nComputing gating signal...")
            gate_signal, gate_label = await _get_gate_signal(
                gate_type=gate_type, ts_arr=ts_arr,
                opens=opens, highs=highs, lows=lows, closes=closes, volumes=volumes,
                signal_name=signal_name, rolling_window=rolling_window,
                check_freq=check_freq, threshold=threshold,
                cycle_indicator=cycle_indicator, cycle_percentile=cycle_percentile,
                cycle_direction=cycle_direction, session=session,
            )
            typer.echo(f"Gate: {gate_label}")

            from ktb.analysis.momentum_strategies import (
                run_ema_crossover_hybrid,
                run_ema_crossover_tf,
            )

            results = []

            # Pure daily EMA crossover (baseline)
            typer.echo(f"Running strategies...")
            typer.echo(f"  [1/7] Pure daily EMA {fast_ema}/{slow_ema}...")
            results.append(run_ema_crossover_tf(
                timestamps_5m=ts_arr, closes_5m=closes,
                gate_signal=gate_signal,
                fast_period=fast_ema, slow_period=slow_ema,
                sub_tf_minutes=1440,
                capital=capital, warmup_bars=warmup_bars,
            ))

            # Pure sub-TF baselines
            for idx, stf in enumerate([240, 480, 720]):
                label = f"{stf // 60}h"
                typer.echo(f"  [{idx+2}/7] Pure {label} EMA {fast_ema}/{slow_ema}...")
                results.append(run_ema_crossover_tf(
                    timestamps_5m=ts_arr, closes_5m=closes,
                    gate_signal=gate_signal,
                    fast_period=fast_ema, slow_period=slow_ema,
                    sub_tf_minutes=stf,
                    capital=capital, warmup_bars=warmup_bars,
                ))

            # Hybrid strategies
            for idx, stf in enumerate([240, 480, 720]):
                label = f"{stf // 60}h"
                typer.echo(f"  [{idx+5}/7] Hybrid daily+{label}...")
                results.append(run_ema_crossover_hybrid(
                    timestamps_5m=ts_arr, closes_5m=closes,
                    gate_signal=gate_signal,
                    fast_period=fast_ema, slow_period=slow_ema,
                    fine_tf_minutes=stf,
                    capital=capital, warmup_bars=warmup_bars,
                ))

            # Baselines
            bs_r = run_buy_sell_backtest(
                timestamps_5m=ts_arr, closes_5m=closes,
                opens_5m=opens, highs_5m=highs, lows_5m=lows,
                volumes_5m=volumes,
                signal_name=signal_name,
                rolling_window_days=rolling_window,
                check_frequency=check_freq,
                threshold=threshold,
                capital=capital,
                warmup_bars=warmup_bars,
            )

            btc_start = float(closes[warmup_bars])
            btc_end = float(closes[-1])
            fee = capital * 0.001
            btc_hold = (capital - fee) / btc_start
            btc_hold_equity = btc_hold * btc_end * (1 - 0.001)
            btc_hold_return = (btc_hold_equity - capital) / capital * 100

            typer.echo(f"\n{'='*103}")
            typer.echo(f"  HYBRID EMA CROSSOVER — {symbol}")
            typer.echo(f"  Entry: daily+fine both bullish | Exit: either bearish (fast exit)")
            typer.echo(f"{'='*103}")

            typer.echo(
                f"\n  {'Strategy':42s} {'Equity':>10s} {'Return':>8s} "
                f"{'MaxDD':>7s} {'Trades':>7s} {'WinRate':>8s} {'Fees':>8s}"
            )
            typer.echo(
                f"  {'-'*42} {'-'*10} {'-'*8} {'-'*7} {'-'*7} {'-'*8} {'-'*8}"
            )

            typer.echo(
                f"  {'Buy-and-hold':42s} "
                f"${btc_hold_equity:>9,.2f} {btc_hold_return:>+7.1f}% "
                f"{'—':>7s} {'2':>7s} {'—':>8s} {'—':>8s}"
            )

            typer.echo(
                f"  {'Baseline buy/sell':42s} "
                f"${bs_r.final_equity:>9,.2f} {bs_r.total_return_pct:>+7.1f}% "
                f"{bs_r.max_drawdown_pct:>6.1f}% {bs_r.num_trades:>7d} "
                f"{'—':>8s} ${bs_r.total_fees:>7,.2f}"
            )

            for r in results:
                typer.echo(
                    f"  {r.name + ' (' + r.params + ')':42s} "
                    f"${r.final_equity:>9,.2f} {r.total_return_pct:>+7.1f}% "
                    f"{r.max_drawdown_pct:>6.1f}% {r.num_trades:>7d} "
                    f"{r.win_rate:>6.1f}% ${r.total_fees:>7,.2f}"
                )

            typer.echo(f"\n{'='*103}")

    asyncio.run(_run())


if __name__ == "__main__":
    app()

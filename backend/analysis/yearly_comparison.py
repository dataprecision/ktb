"""Year-by-year comparison: Buy & Hold vs EMA gate vs thermocap p70.
All with 5% stop loss, BB>0.85 filter, hybrid daily+12h EMA 9/21."""
import asyncio
from datetime import datetime, timedelta, timezone

import numpy as np


def _run_hybrid_with_stop(
    timestamps_5m, closes_5m, gate_signal,
    tf_indicators, tf_data, bar_fine_key,
    filters, stop_pct=5.0,
    fast_period=9, slow_period=21, fine_tf_minutes=720,
    capital=1200.0, warmup_bars=0, fee_rate=0.001,
):
    """Run hybrid EMA crossover with stop loss, return full equity curve."""
    from ktb.analysis.momentum_strategies import _resample_to_tf, compute_ema

    n = len(timestamps_5m)

    daily_keys, daily_groups, daily_closes, daily_key_to_idx = _resample_to_tf(
        timestamps_5m, closes_5m, 1440,
    )
    daily_fast = compute_ema(daily_closes, fast_period)
    daily_slow = compute_ema(daily_closes, slow_period)

    fine_keys, fine_groups, fine_closes, fine_key_to_idx = _resample_to_tf(
        timestamps_5m, closes_5m, fine_tf_minutes,
    )
    fine_fast = compute_ema(fine_closes, fast_period)
    fine_slow = compute_ema(fine_closes, slow_period)

    bar_daily_key = [None] * n
    for key, indices in daily_groups.items():
        for idx in indices:
            bar_daily_key[idx] = key

    usdt = capital
    btc = 0.0
    holding = False
    entry_price = 0.0
    total_fees = 0.0
    num_trades = 0
    wins = 0
    stopped = 0

    equity_curve = []
    peak_equity = capital
    max_dd = 0.0

    daily_bullish = False
    fine_bullish = False
    current_daily = None
    current_fine = None

    for i in range(warmup_bars, n):
        c = float(closes_5m[i])
        on = bool(gate_signal[i])

        dk = bar_daily_key[i]
        if dk != current_daily:
            current_daily = dk
            didx = daily_key_to_idx.get(dk, -1)
            if didx > 0:
                f = daily_fast[didx - 1]
                s = daily_slow[didx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    daily_bullish = f > s

        fk = bar_fine_key[i]
        if fk != current_fine:
            current_fine = fk
            fidx = fine_key_to_idx.get(fk, -1)
            if fidx > 0:
                f = fine_fast[fidx - 1]
                s = fine_slow[fidx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    fine_bullish = f > s

        # Stop loss check
        if holding and stop_pct > 0:
            dd_from_entry = (c - entry_price) / entry_price * 100
            if dd_from_entry <= -stop_pct:
                gross = btc * c
                fee = gross * fee_rate
                total_fees += fee
                usdt = gross - fee
                btc = 0.0
                holding = False
                num_trades += 1
                stopped += 1
                equity = usdt
                equity_curve.append(equity)
                if equity > peak_equity:
                    peak_equity = equity
                dd = (equity - peak_equity) / peak_equity * 100 if peak_equity > 0 else 0.0
                if dd < max_dd:
                    max_dd = dd
                continue

        # Macro OFF
        if not on:
            if holding:
                gross = btc * c
                fee = gross * fee_rate
                total_fees += fee
                usdt = gross - fee
                btc = 0.0
                holding = False
                num_trades += 1
                if c > entry_price:
                    wins += 1

        # ON + holding + either bearish
        elif on and holding and (not fine_bullish or not daily_bullish):
            gross = btc * c
            fee = gross * fee_rate
            total_fees += fee
            usdt = gross - fee
            btc = 0.0
            holding = False
            num_trades += 1
            if c > entry_price:
                wins += 1

        # ON + both bullish + not holding: check filters, enter
        elif on and not holding and daily_bullish and fine_bullish:
            fidx_check = tf_data.tf_key_to_idx.get(fk, -1)
            check_idx = fidx_check - 1 if fidx_check > 0 else -1

            filters_pass = True
            if check_idx >= 0:
                for ind_name, op, thresh in filters:
                    arr = tf_indicators.get(ind_name)
                    if arr is None or check_idx >= len(arr):
                        filters_pass = False
                        break
                    val = float(arr[check_idx])
                    if np.isnan(val):
                        filters_pass = False
                        break
                    if op == ">" and not (val > thresh):
                        filters_pass = False
                        break
                    elif op == "<" and not (val < thresh):
                        filters_pass = False
                        break
            else:
                filters_pass = False

            if filters_pass:
                fee = usdt * fee_rate
                total_fees += fee
                btc = (usdt - fee) / c
                usdt = 0.0
                holding = True
                entry_price = c

        equity = usdt + btc * c if holding else usdt
        equity_curve.append(equity)
        if equity > peak_equity:
            peak_equity = equity
        dd = (equity - peak_equity) / peak_equity * 100 if peak_equity > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    if holding:
        gross = btc * float(closes_5m[-1])
        fee = gross * fee_rate
        total_fees += fee
        usdt = gross - fee
        num_trades += 1
        if float(closes_5m[-1]) > entry_price:
            wins += 1

    return equity_curve, num_trades, wins, max_dd, stopped


async def main():
    from ktb.analysis.ema_gated_backtest import (
        _compute_cycle_gate_signal,
        _compute_gated_signal,
    )
    from ktb.analysis.momentum_strategies import _resample_to_tf, resample_to_tf_ohlcv
    from ktb.analysis.trade_analyzer import compute_tf_indicators
    from ktb.data.candle_store import CandleStore
    from ktb.data.cycle_indicator_store import CycleIndicatorStore
    from ktb.data.schemas import Timeframe
    from ktb.models.base import async_session_factory

    symbol = "BTC/USDT"
    tf = Timeframe("5m")
    start = datetime(2017, 9, 1, tzinfo=timezone.utc)
    end = datetime(2026, 2, 1, tzinfo=timezone.utc)
    capital = 1200.0
    fine_tf = 720
    stop_pct = 5.0

    async with async_session_factory() as session:
        store = CandleStore(session)
        warmup_start = start - timedelta(days=250)
        candles = await store.get_candles(symbol, tf, warmup_start, end)
        if not candles:
            print("No data")
            return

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
        n = len(ts_arr)

        # ── Gate signals ──
        print("Computing EMA gate...")
        ema_gate = _compute_gated_signal(
            ts_arr, opens, highs, lows, closes, volumes,
            signal_name="ema_spread", rolling_window_days=90,
            check_frequency="daily", threshold=-0.002,
        )

        print("Computing thermocap p70 gate...")
        ci_store = CycleIndicatorStore(session)
        dates, matrix, columns = await ci_store.get_indicators()
        thermo_gate = _compute_cycle_gate_signal(
            ts_arr, dates, matrix, columns,
            indicator_name="thermocap_multiple",
            percentile_threshold=70.0,
            direction="below",
        )

        # ── Shared setup ──
        print("Computing 12h indicators...")
        tf_data = resample_to_tf_ohlcv(ts_arr, opens, highs, lows, closes, volumes, fine_tf)
        tf_indicators = compute_tf_indicators(tf_data)
        fine_keys, fine_groups, fine_closes, fine_key_to_idx = _resample_to_tf(
            ts_arr, closes, fine_tf,
        )
        bar_fine_key: list[str | None] = [None] * n
        for key, indices in fine_groups.items():
            for idx in indices:
                bar_fine_key[idx] = key

        F_BB = ("bb_position", ">", 0.85)

        # ── Run strategies with 5% stop ──
        print(f"Running EMA gate + BB + {stop_pct}% stop...")
        ema_curve, ema_trades, ema_wins, ema_dd, ema_stopped = _run_hybrid_with_stop(
            ts_arr, closes, ema_gate,
            tf_indicators, tf_data, bar_fine_key,
            filters=[F_BB], stop_pct=stop_pct,
            capital=capital, warmup_bars=warmup_bars,
        )

        print(f"Running thermocap p70 + BB + {stop_pct}% stop...")
        th_curve, th_trades, th_wins, th_dd, th_stopped = _run_hybrid_with_stop(
            ts_arr, closes, thermo_gate,
            tf_indicators, tf_data, bar_fine_key,
            filters=[F_BB], stop_pct=stop_pct,
            capital=capital, warmup_bars=warmup_bars,
        )

        # ── Buy & hold ──
        print("Computing buy & hold...")
        entry_price = float(closes[warmup_bars])
        btc_held = capital / entry_price
        bh_curve = [btc_held * float(closes[i]) for i in range(warmup_bars, n)]

        active_ts = timestamps[warmup_bars:]

        assert len(active_ts) == len(ema_curve) == len(th_curve) == len(bh_curve)

        # ── Year groups ──
        year_groups: dict[int, list[int]] = {}
        for i, ts in enumerate(active_ts):
            y = ts.year
            if y not in year_groups:
                year_groups[y] = []
            year_groups[y].append(i)

        def yearly_stats(curve, indices):
            start_eq = curve[indices[0]]
            end_eq = curve[indices[-1]]
            ret = (end_eq - start_eq) / start_eq * 100 if start_eq > 0 else 0.0
            peak = curve[indices[0]]
            max_dd = 0.0
            for idx in indices:
                eq = curve[idx]
                if eq > peak:
                    peak = eq
                dd = (eq - peak) / peak * 100 if peak > 0 else 0.0
                if dd < max_dd:
                    max_dd = dd
            return ret, max_dd, end_eq

        def total_maxdd(curve):
            peak = curve[0]
            dd = 0.0
            for v in curve:
                if v > peak:
                    peak = v
                d = (v - peak) / peak * 100
                if d < dd:
                    dd = d
            return dd

        # ── Print ──
        W = 109
        print()
        print("=" * W)
        print(f"  YEAR-BY-YEAR COMPARISON — BTC/USDT — Hybrid EMA 9/21 + BB>0.85 + {stop_pct:.0f}% Stop")
        print("=" * W)
        print()
        print(f"  {'':>6s}  |  {'BUY & HOLD':^30s}  |  {'EMA gate -0.002':^30s}  |  {'THERMOCAP p70':^30s}")
        print(f"  {'Year':>6s}  |  {'Return':>8s} {'MaxDD':>8s} {'Equity':>10s}  |  {'Return':>8s} {'MaxDD':>8s} {'Equity':>10s}  |  {'Return':>8s} {'MaxDD':>8s} {'Equity':>10s}")
        print(f"  {'-'*6}--+--{'-'*30}--+--{'-'*30}--+--{'-'*30}")

        for year in sorted(year_groups.keys()):
            idx = year_groups[year]
            bh_ret, bh_dd, bh_eq = yearly_stats(bh_curve, idx)
            ema_ret, ema_mdd, ema_eq = yearly_stats(ema_curve, idx)
            th_ret, th_mdd, th_eq = yearly_stats(th_curve, idx)

            # Highlight best return
            rets = [bh_ret, ema_ret, th_ret]
            best = max(rets)

            def fmt_ret(r):
                s = f"{r:>+7.1f}%"
                return f" {s}" if r == best else f" {s}"

            print(
                f"  {year:>6d}  |  {bh_ret:>+7.1f}% {bh_dd:>7.1f}% ${bh_eq:>9,.0f}"
                f"  |  {ema_ret:>+7.1f}% {ema_mdd:>7.1f}% ${ema_eq:>9,.0f}"
                f"  |  {th_ret:>+7.1f}% {th_mdd:>7.1f}% ${th_eq:>9,.0f}"
            )

        print(f"  {'-'*6}--+--{'-'*30}--+--{'-'*30}--+--{'-'*30}")

        # Totals
        bh_total = (bh_curve[-1] - capital) / capital * 100
        ema_total = (ema_curve[-1] - capital) / capital * 100
        th_total = (th_curve[-1] - capital) / capital * 100
        bh_tdd = total_maxdd(bh_curve)
        ema_tdd = total_maxdd(ema_curve)
        th_tdd = total_maxdd(th_curve)

        print(
            f"  {'TOTAL':>6s}  |  {bh_total:>+7.1f}% {bh_tdd:>7.1f}% ${bh_curve[-1]:>9,.0f}"
            f"  |  {ema_total:>+7.1f}% {ema_tdd:>7.1f}% ${ema_curve[-1]:>9,.0f}"
            f"  |  {th_total:>+7.1f}% {th_tdd:>7.1f}% ${th_curve[-1]:>9,.0f}"
        )

        ema_wr = (ema_wins / ema_trades * 100) if ema_trades > 0 else 0
        th_wr = (th_wins / th_trades * 100) if th_trades > 0 else 0

        print(f"  {'':>6s}  |  {'Ret/DD':>8s}: {abs(bh_total/bh_tdd):>5.1f}x {'':>16s}"
              f"  |  {'Ret/DD':>8s}: {abs(ema_total/ema_tdd):>5.1f}x {'':>16s}"
              f"  |  {'Ret/DD':>8s}: {abs(th_total/th_tdd):>5.1f}x {'':>16s}")
        print(f"  {'':>6s}  |  {'':>30s}"
              f"  |  {'Trades':>8s}: {ema_trades:>3d}  WR: {ema_wr:>4.1f}% {'':>6s}"
              f"  |  {'Trades':>8s}: {th_trades:>3d}  WR: {th_wr:>4.1f}% {'':>6s}")
        print(f"  {'':>6s}  |  {'':>30s}"
              f"  |  {'Stopped':>8s}: {ema_stopped:>3d} {'':>17s}"
              f"  |  {'Stopped':>8s}: {th_stopped:>3d} {'':>17s}")
        print("=" * W)

        # ── Bear market resilience ──
        print()
        print("  BEAR MARKET RESILIENCE (2018 + 2022 combined):")
        bear_years = [2018, 2022]
        for label, curve in [("Buy & Hold", bh_curve), ("EMA gate", ema_curve), ("Thermocap p70", th_curve)]:
            total_bear_ret = 1.0
            worst_dd = 0.0
            for y in bear_years:
                if y in year_groups:
                    idx = year_groups[y]
                    ret, dd, _ = yearly_stats(curve, idx)
                    total_bear_ret *= (1 + ret / 100)
                    if dd < worst_dd:
                        worst_dd = dd
            bear_cumulative = (total_bear_ret - 1) * 100
            print(f"    {label:<16s}: cumulative {bear_cumulative:>+7.1f}%, worst year DD {worst_dd:>6.1f}%")

        # ── Bull market capture ──
        print()
        print("  BULL MARKET CAPTURE (2020 + 2021 + 2024 combined):")
        bull_years = [2020, 2021, 2024]
        for label, curve in [("Buy & Hold", bh_curve), ("EMA gate", ema_curve), ("Thermocap p70", th_curve)]:
            total_bull_ret = 1.0
            for y in bull_years:
                if y in year_groups:
                    idx = year_groups[y]
                    ret, _, _ = yearly_stats(curve, idx)
                    total_bull_ret *= (1 + ret / 100)
            bull_cumulative = (total_bull_ret - 1) * 100
            print(f"    {label:<16s}: cumulative {bull_cumulative:>+8.1f}%")

        print()


if __name__ == "__main__":
    asyncio.run(main())

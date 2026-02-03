"""Analyze overlap between EMA gate and thermocap p70 gate signals."""
import asyncio
from datetime import datetime, timedelta, timezone

import numpy as np


async def main():
    from ktb.analysis.ema_gated_backtest import (
        _compute_cycle_gate_signal,
        _compute_gated_signal,
    )
    from ktb.data.candle_store import CandleStore
    from ktb.data.cycle_indicator_store import CycleIndicatorStore
    from ktb.data.schemas import Timeframe
    from ktb.models.base import async_session_factory

    symbol = "BTC/USDT"
    tf = Timeframe("5m")
    start = datetime(2017, 9, 1, tzinfo=timezone.utc)
    end = datetime(2026, 2, 1, tzinfo=timezone.utc)

    async with async_session_factory() as session:
        store = CandleStore(session)
        warmup_start = start - timedelta(days=250)
        candles = await store.get_candles(symbol, tf, warmup_start, end)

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

        # Slice to active period only
        ema = ema_gate[warmup_bars:]
        thermo = thermo_gate[warmup_bars:]
        active_ts = timestamps[warmup_bars:]
        active_closes = closes[warmup_bars:]
        n = len(ema)

        # ── Overall overlap stats ──
        both_on = np.sum(ema & thermo)
        both_off = np.sum(~ema & ~thermo)
        ema_only = np.sum(ema & ~thermo)
        thermo_only = np.sum(~ema & thermo)
        ema_on = np.sum(ema)
        thermo_on = np.sum(thermo)

        W = 90
        print()
        print("=" * W)
        print("  GATE SIGNAL OVERLAP — EMA gate -0.002 vs thermocap p70")
        print("=" * W)
        print()
        print(f"  Total 5m bars: {n:,}")
        print()
        print(f"  {'State':<25s} {'Bars':>10s} {'% of Time':>10s}")
        print(f"  {'-'*25} {'-'*10} {'-'*10}")
        print(f"  {'BOTH ON (agree: trade)':.<25s} {both_on:>10,} {both_on/n*100:>9.1f}%")
        print(f"  {'BOTH OFF (agree: wait)':.<25s} {both_off:>10,} {both_off/n*100:>9.1f}%")
        print(f"  {'EMA only (disagree)':.<25s} {ema_only:>10,} {ema_only/n*100:>9.1f}%")
        print(f"  {'Thermo only (disagree)':.<25s} {thermo_only:>10,} {thermo_only/n*100:>9.1f}%")
        print()
        agreement = (both_on + both_off) / n * 100
        print(f"  Agreement rate: {agreement:.1f}%")
        print(f"  EMA ON total:    {ema_on/n*100:.1f}% of time")
        print(f"  Thermo ON total: {thermo_on/n*100:.1f}% of time")

        # ── Year-by-year overlap ──
        year_groups: dict[int, list[int]] = {}
        for i, ts in enumerate(active_ts):
            y = ts.year
            if y not in year_groups:
                year_groups[y] = []
            year_groups[y].append(i)

        print()
        print(f"  {'Year':>6s}  {'EMA ON%':>8s}  {'Therm ON%':>10s}  {'Both ON%':>9s}  {'Both OFF%':>10s}  {'Agree%':>7s}  {'EMA only':>9s}  {'Therm only':>11s}")
        print(f"  {'-'*6}  {'-'*8}  {'-'*10}  {'-'*9}  {'-'*10}  {'-'*7}  {'-'*9}  {'-'*11}")

        for year in sorted(year_groups.keys()):
            idx = year_groups[year]
            ny = len(idx)
            e = np.array([ema[i] for i in idx])
            t = np.array([thermo[i] for i in idx])
            bon = np.sum(e & t)
            boff = np.sum(~e & ~t)
            eo = np.sum(e & ~t)
            to = np.sum(~e & t)
            agr = (bon + boff) / ny * 100
            print(
                f"  {year:>6d}  {np.sum(e)/ny*100:>7.1f}%  {np.sum(t)/ny*100:>9.1f}%"
                f"  {bon/ny*100:>8.1f}%  {boff/ny*100:>9.1f}%"
                f"  {agr:>6.1f}%  {eo/ny*100:>8.1f}%  {to/ny*100:>10.1f}%"
            )

        # ── Transition timeline: show when gates disagree ──
        print()
        print("=" * W)
        print("  DISAGREEMENT PERIODS (one ON, other OFF) — daily summary")
        print("=" * W)
        print()

        # Resample to daily for readability
        daily_data: dict[str, dict] = {}
        for i in range(n):
            day = active_ts[i].strftime("%Y-%m-%d")
            if day not in daily_data:
                daily_data[day] = {"ema_on": 0, "thermo_on": 0, "total": 0, "close": 0.0}
            daily_data[day]["total"] += 1
            if ema[i]:
                daily_data[day]["ema_on"] += 1
            if thermo[i]:
                daily_data[day]["thermo_on"] += 1
            daily_data[day]["close"] = float(active_closes[i])

        # Find disagreement stretches
        print(f"  {'Start':>12s} {'End':>12s} {'Days':>5s}  {'State':>20s}  {'BTC Price':>12s}")
        print(f"  {'-'*12} {'-'*12} {'-'*5}  {'-'*20}  {'-'*12}")

        sorted_days = sorted(daily_data.keys())
        prev_state = None
        stretch_start = None
        stretch_price = 0.0

        for day in sorted_days:
            d = daily_data[day]
            ema_pct = d["ema_on"] / d["total"]
            thermo_pct = d["thermo_on"] / d["total"]

            # Classify day (majority rule)
            ema_day = ema_pct > 0.5
            thermo_day = thermo_pct > 0.5

            if ema_day and not thermo_day:
                state = "EMA ON / Thermo OFF"
            elif not ema_day and thermo_day:
                state = "Thermo ON / EMA OFF"
            else:
                state = None  # agreement

            if state != prev_state:
                if prev_state is not None and stretch_start is not None:
                    days_count = (datetime.strptime(prev_day, "%Y-%m-%d") -
                                  datetime.strptime(stretch_start, "%Y-%m-%d")).days + 1
                    if days_count >= 7:  # only show stretches >= 7 days
                        print(
                            f"  {stretch_start:>12s} {prev_day:>12s} {days_count:>5d}"
                            f"  {prev_state:>20s}  ${stretch_price:>10,.0f}"
                        )
                stretch_start = day
                stretch_price = d["close"]
                prev_state = state

            prev_day = day

        # Last stretch
        if prev_state is not None and stretch_start is not None:
            days_count = (datetime.strptime(prev_day, "%Y-%m-%d") -
                          datetime.strptime(stretch_start, "%Y-%m-%d")).days + 1
            if days_count >= 7:
                print(
                    f"  {stretch_start:>12s} {prev_day:>12s} {days_count:>5d}"
                    f"  {prev_state:>20s}  ${stretch_price:>10,.0f}"
                )

        # ── What-if: BOTH gates must agree (AND) vs EITHER gate (OR) ──
        print()
        print("=" * W)
        print("  COMBINED GATE STRATEGIES")
        print("=" * W)
        print()

        from ktb.analysis.momentum_strategies import _resample_to_tf, resample_to_tf_ohlcv
        from ktb.analysis.trade_analyzer import compute_tf_indicators

        # Rebuild full arrays for backtest
        fine_tf = 720
        tf_data = resample_to_tf_ohlcv(ts_arr, opens, highs, lows, closes, volumes, fine_tf)
        tf_indicators = compute_tf_indicators(tf_data)
        fine_keys, fine_groups, fine_closes, fine_key_to_idx = _resample_to_tf(
            ts_arr, closes, fine_tf,
        )
        bar_fine_key: list[str | None] = [None] * len(ts_arr)
        for key, indices in fine_groups.items():
            for idx in indices:
                bar_fine_key[idx] = key

        F_BB = ("bb_position", ">", 0.85)

        # Import the stop-loss runner from yearly_comparison
        import importlib.util
        import os
        spec = importlib.util.spec_from_file_location(
            "yearly_comparison",
            os.path.join(os.path.dirname(__file__), "yearly_comparison.py"),
        )
        yc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(yc)

        # Build combined gate signals
        gate_and = ema_gate & thermo_gate   # both must agree
        gate_or = ema_gate | thermo_gate    # either is enough

        configs = [
            ("EMA only", ema_gate),
            ("Thermocap only", thermo_gate),
            ("BOTH agree (AND)", gate_and),
            ("EITHER on (OR)", gate_or),
        ]

        print(f"  {'Strategy':<22s}  {'Return':>8s}  {'MaxDD':>7s}  {'Ret/DD':>7s}  {'Trades':>7s}  {'WR':>6s}  {'ON%':>6s}")
        print(f"  {'-'*22}  {'-'*8}  {'-'*7}  {'-'*7}  {'-'*7}  {'-'*6}  {'-'*6}")

        for label, gate in configs:
            curve, trades, wins, dd, stopped = yc._run_hybrid_with_stop(
                ts_arr, closes, gate,
                tf_indicators, tf_data, bar_fine_key,
                filters=[F_BB], stop_pct=5.0,
                capital=1200.0, warmup_bars=warmup_bars,
            )
            ret = (curve[-1] - 1200.0) / 1200.0 * 100
            wr = (wins / trades * 100) if trades > 0 else 0
            retdd = abs(ret / dd) if dd != 0 else 0
            on_pct = np.sum(gate[warmup_bars:]) / len(gate[warmup_bars:]) * 100
            print(
                f"  {label:<22s}  {ret:>+7.1f}%  {dd:>6.1f}%  {retdd:>6.1f}x  {trades:>7d}  {wr:>5.1f}%  {on_pct:>5.1f}%"
            )

        print()
        print("=" * W)


if __name__ == "__main__":
    asyncio.run(main())

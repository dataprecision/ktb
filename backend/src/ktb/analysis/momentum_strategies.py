"""Momentum strategies for ON-period trading.

Three strategies that operate within the ema_spread signal's ON periods:
1. Trailing Stop -- buy at ON, trail peak price, exit on X% drawdown from peak
2. EMA Crossover -- trade daily EMA crossovers within ON periods
3. RSI Pullback -- buy daily RSI dips, sell RSI peaks within ON periods

All share the same macro signal (ema_spread 90d daily > threshold) for ON/OFF gating.
The gate signal is pre-computed and passed in to avoid redundant computation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

import numpy as np


@dataclass
class StrategyResult:
    """Result of a momentum strategy backtest."""

    name: str
    params: str  # human-readable parameter summary
    final_equity: float
    total_return_pct: float
    max_drawdown_pct: float
    num_trades: int
    total_fees: float
    win_rate: float  # % of round-trip trades that were profitable
    equity_curve: list[float] = field(default_factory=list)


@dataclass
class DailyData:
    """Pre-computed daily resampled data."""

    day_keys: list[str]
    day_groups: dict[str, list[int]]
    closes: np.ndarray
    day_key_to_idx: dict[str, int]


# ── Helpers ───────────────────────────────────────────────────────────


def _ts_to_day_key(ts) -> str:
    if isinstance(ts, np.datetime64):
        ts = ts.astype("datetime64[ms]").astype(datetime)
    return ts.strftime("%Y-%m-%d")


def resample_to_daily(
    timestamps_5m: np.ndarray,
    opens_5m: np.ndarray,
    highs_5m: np.ndarray,
    lows_5m: np.ndarray,
    closes_5m: np.ndarray,
    volumes_5m: np.ndarray,
) -> DailyData:
    """Resample 5m bars to daily OHLCV."""
    day_groups: dict[str, list[int]] = {}
    for i in range(len(timestamps_5m)):
        dk = _ts_to_day_key(timestamps_5m[i])
        if dk not in day_groups:
            day_groups[dk] = []
        day_groups[dk].append(i)

    day_keys = list(day_groups.keys())
    n_days = len(day_keys)
    d_c = np.empty(n_days, dtype=np.float64)

    for j, key in enumerate(day_keys):
        idx = day_groups[key]
        d_c[j] = closes_5m[idx[-1]]

    return DailyData(
        day_keys=day_keys,
        day_groups=day_groups,
        closes=d_c,
        day_key_to_idx={k: j for j, k in enumerate(day_keys)},
    )


def compute_ema(data: np.ndarray, period: int) -> np.ndarray:
    """Compute exponential moving average with SMA seed."""
    ema = np.full_like(data, np.nan)
    if len(data) < period:
        return ema
    ema[period - 1] = np.mean(data[:period])
    k = 2.0 / (period + 1)
    for i in range(period, len(data)):
        ema[i] = data[i] * k + ema[i - 1] * (1 - k)
    return ema


def compute_rsi(closes: np.ndarray, period: int = 14) -> np.ndarray:
    """Compute RSI using Wilder's smoothing."""
    n = len(closes)
    rsi = np.full(n, np.nan)
    if n < period + 1:
        return rsi

    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)

    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])

    if avg_loss == 0:
        rsi[period] = 100.0
    else:
        rsi[period] = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            rsi[i + 1] = 100.0
        else:
            rsi[i + 1] = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)

    return rsi


# ── Strategy 1: Trailing Stop ────────────────────────────────────────


def run_trailing_stop(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    highs_5m: np.ndarray,
    gate_signal: np.ndarray,
    daily_data: DailyData | None = None,
    trail_pct: float = 10.0,
    reentry: str = "immediate",  # "immediate", "ema", "none"
    reentry_ema_period: int = 9,
    capital: float = 1200.0,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,
) -> StrategyResult:
    """Trailing stop strategy.

    Buy at signal ON. Track peak price (using bar highs). If close drops
    trail_pct% from peak, sell. Re-entry depends on mode:
      - immediate: buy back on the next bar
      - ema: wait for close > daily EMA(reentry_ema_period)
      - none: stay out until next OFF->ON cycle
    """
    n = len(timestamps_5m)

    # For 'ema' reentry, compute daily EMA
    prev_ema = np.nan
    daily_ema = None
    if reentry == "ema" and daily_data is not None:
        daily_ema = compute_ema(daily_data.closes, reentry_ema_period)

    usdt = capital
    btc = 0.0
    holding = False
    stopped = False
    peak_price = 0.0
    entry_price = 0.0
    total_fees = 0.0
    num_trades = 0
    wins = 0

    equity_curve: list[float] = []
    peak_equity = capital
    max_dd = 0.0

    current_day: str | None = None

    for i in range(warmup_bars, n):
        c = float(closes_5m[i])
        h = float(highs_5m[i])
        on = bool(gate_signal[i])

        # Update daily EMA lookup at day boundaries
        if reentry == "ema" and daily_ema is not None:
            dk = _ts_to_day_key(timestamps_5m[i])
            if dk != current_day:
                current_day = dk
                didx = daily_data.day_key_to_idx.get(dk, -1)
                if didx > 0 and not np.isnan(daily_ema[didx - 1]):
                    prev_ema = float(daily_ema[didx - 1])

        # ── Signal OFF: sell everything, reset stopped ──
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
            stopped = False

        # ── Signal ON + not holding + not stopped: buy ──
        elif on and not holding and not stopped:
            fee = usdt * fee_rate
            total_fees += fee
            btc = (usdt - fee) / c
            usdt = 0.0
            holding = True
            entry_price = c
            peak_price = h

        # ── Signal ON + holding: track peak, check stop ──
        elif on and holding:
            if h > peak_price:
                peak_price = h
            dd_from_peak = (peak_price - c) / peak_price * 100
            if dd_from_peak >= trail_pct:
                # Stop triggered
                gross = btc * c
                fee = gross * fee_rate
                total_fees += fee
                usdt = gross - fee
                btc = 0.0
                holding = False
                num_trades += 1
                if c > entry_price:
                    wins += 1
                stopped = True

        # ── Signal ON + stopped: check re-entry ──
        elif on and stopped:
            should_reenter = False
            if reentry == "immediate":
                should_reenter = True
            elif reentry == "ema" and not np.isnan(prev_ema):
                should_reenter = c > prev_ema
            # 'none': stay stopped

            if should_reenter:
                fee = usdt * fee_rate
                total_fees += fee
                btc = (usdt - fee) / c
                usdt = 0.0
                holding = True
                entry_price = c
                peak_price = h
                stopped = False

        # Track equity & drawdown
        equity = usdt + btc * c if holding else usdt
        equity_curve.append(equity)
        if equity > peak_equity:
            peak_equity = equity
        dd = (equity - peak_equity) / peak_equity * 100 if peak_equity > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    # Close out if still holding
    if holding:
        gross = btc * float(closes_5m[-1])
        fee = gross * fee_rate
        total_fees += fee
        usdt = gross - fee
        num_trades += 1
        if float(closes_5m[-1]) > entry_price:
            wins += 1

    final_eq = equity_curve[-1] if equity_curve else capital
    total_ret = (final_eq - capital) / capital * 100
    wr = (wins / num_trades * 100) if num_trades > 0 else 0.0

    return StrategyResult(
        name="Trailing Stop",
        params=f"trail={trail_pct}% re={reentry}",
        final_equity=round(final_eq, 2),
        total_return_pct=round(total_ret, 2),
        max_drawdown_pct=round(max_dd, 1),
        num_trades=num_trades,
        total_fees=round(total_fees, 2),
        win_rate=round(wr, 1),
        equity_curve=equity_curve,
    )


# ── Strategy 2: EMA Crossover ────────────────────────────────────────


def run_ema_crossover(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    gate_signal: np.ndarray,
    daily_data: DailyData,
    fast_period: int = 9,
    slow_period: int = 21,
    capital: float = 1200.0,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,
) -> StrategyResult:
    """EMA crossover within ON periods.

    Buy when daily fast EMA > slow EMA (bullish). Sell on bearish cross
    or signal OFF. Uses previous day's EMA values (no look-ahead).
    """
    n = len(timestamps_5m)

    fast_ema = compute_ema(daily_data.closes, fast_period)
    slow_ema = compute_ema(daily_data.closes, slow_period)

    usdt = capital
    btc = 0.0
    holding = False
    entry_price = 0.0
    total_fees = 0.0
    num_trades = 0
    wins = 0

    equity_curve: list[float] = []
    peak_equity = capital
    max_dd = 0.0

    # Track previous day's EMA state
    bullish = False
    current_day: str | None = None

    for i in range(warmup_bars, n):
        c = float(closes_5m[i])
        on = bool(gate_signal[i])

        # Update EMA state at day boundaries (use previous day's values)
        dk = _ts_to_day_key(timestamps_5m[i])
        if dk != current_day:
            current_day = dk
            didx = daily_data.day_key_to_idx.get(dk, -1)
            if didx > 0:
                f = fast_ema[didx - 1]
                s = slow_ema[didx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    bullish = f > s

        # ── Signal OFF: sell if holding ──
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

        # ── Signal ON + bullish cross + not holding: buy ──
        elif on and bullish and not holding:
            fee = usdt * fee_rate
            total_fees += fee
            btc = (usdt - fee) / c
            usdt = 0.0
            holding = True
            entry_price = c

        # ── Signal ON + bearish cross + holding: sell ──
        elif on and not bullish and holding:
            gross = btc * c
            fee = gross * fee_rate
            total_fees += fee
            usdt = gross - fee
            btc = 0.0
            holding = False
            num_trades += 1
            if c > entry_price:
                wins += 1

        # Track equity & drawdown
        equity = usdt + btc * c if holding else usdt
        equity_curve.append(equity)
        if equity > peak_equity:
            peak_equity = equity
        dd = (equity - peak_equity) / peak_equity * 100 if peak_equity > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    # Close out if still holding
    if holding:
        gross = btc * float(closes_5m[-1])
        fee = gross * fee_rate
        total_fees += fee
        usdt = gross - fee
        num_trades += 1
        if float(closes_5m[-1]) > entry_price:
            wins += 1

    final_eq = equity_curve[-1] if equity_curve else capital
    total_ret = (final_eq - capital) / capital * 100
    wr = (wins / num_trades * 100) if num_trades > 0 else 0.0

    return StrategyResult(
        name="EMA Crossover",
        params=f"fast={fast_period} slow={slow_period}",
        final_equity=round(final_eq, 2),
        total_return_pct=round(total_ret, 2),
        max_drawdown_pct=round(max_dd, 1),
        num_trades=num_trades,
        total_fees=round(total_fees, 2),
        win_rate=round(wr, 1),
        equity_curve=equity_curve,
    )


# ── Strategy 3: RSI Pullback ─────────────────────────────────────────


def run_rsi_pullback(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    gate_signal: np.ndarray,
    daily_data: DailyData,
    rsi_buy: float = 35.0,
    rsi_sell: float = 70.0,
    rsi_period: int = 14,
    capital: float = 1200.0,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,
) -> StrategyResult:
    """RSI pullback within ON periods.

    Buy when daily RSI dips below rsi_buy. Sell when RSI rises above
    rsi_sell, or on signal OFF. Uses previous day's RSI (no look-ahead).
    """
    n = len(timestamps_5m)

    daily_rsi = compute_rsi(daily_data.closes, rsi_period)

    usdt = capital
    btc = 0.0
    holding = False
    entry_price = 0.0
    total_fees = 0.0
    num_trades = 0
    wins = 0

    equity_curve: list[float] = []
    peak_equity = capital
    max_dd = 0.0

    prev_rsi = np.nan
    current_day: str | None = None

    for i in range(warmup_bars, n):
        c = float(closes_5m[i])
        on = bool(gate_signal[i])

        # Update RSI at day boundaries
        dk = _ts_to_day_key(timestamps_5m[i])
        if dk != current_day:
            current_day = dk
            didx = daily_data.day_key_to_idx.get(dk, -1)
            if didx > 0 and not np.isnan(daily_rsi[didx - 1]):
                prev_rsi = float(daily_rsi[didx - 1])

        # ── Signal OFF: sell if holding ──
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

        # ── Signal ON + RSI below buy level + not holding: buy ──
        elif on and not holding and not np.isnan(prev_rsi) and prev_rsi < rsi_buy:
            fee = usdt * fee_rate
            total_fees += fee
            btc = (usdt - fee) / c
            usdt = 0.0
            holding = True
            entry_price = c

        # ── Signal ON + RSI above sell level + holding: sell ──
        elif on and holding and not np.isnan(prev_rsi) and prev_rsi > rsi_sell:
            gross = btc * c
            fee = gross * fee_rate
            total_fees += fee
            usdt = gross - fee
            btc = 0.0
            holding = False
            num_trades += 1
            if c > entry_price:
                wins += 1

        # Track equity & drawdown
        equity = usdt + btc * c if holding else usdt
        equity_curve.append(equity)
        if equity > peak_equity:
            peak_equity = equity
        dd = (equity - peak_equity) / peak_equity * 100 if peak_equity > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    # Close out if still holding
    if holding:
        gross = btc * float(closes_5m[-1])
        fee = gross * fee_rate
        total_fees += fee
        usdt = gross - fee
        num_trades += 1
        if float(closes_5m[-1]) > entry_price:
            wins += 1

    final_eq = equity_curve[-1] if equity_curve else capital
    total_ret = (final_eq - capital) / capital * 100
    wr = (wins / num_trades * 100) if num_trades > 0 else 0.0

    return StrategyResult(
        name="RSI Pullback",
        params=f"buy<{rsi_buy} sell>{rsi_sell}",
        final_equity=round(final_eq, 2),
        total_return_pct=round(total_ret, 2),
        max_drawdown_pct=round(max_dd, 1),
        num_trades=num_trades,
        total_fees=round(total_fees, 2),
        win_rate=round(wr, 1),
        equity_curve=equity_curve,
    )


# ── Strategy 4: Hybrid EMA Crossover (daily direction + 4h timing) ───


def run_ema_crossover_hybrid(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    gate_signal: np.ndarray,
    fast_period: int = 9,
    slow_period: int = 21,
    fine_tf_minutes: int = 240,
    capital: float = 1200.0,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,
) -> StrategyResult:
    """Hybrid EMA crossover: daily for direction, sub-timeframe for timing.

    Entry: requires BOTH daily EMA bullish AND fine-TF EMA bullish.
    Exit: triggers on EITHER fine-TF bearish cross OR daily bearish cross.
    Re-entry: if fine-TF exits but daily still bullish, re-enter when
              fine-TF crosses back up.

    This gives daily's return quality (fewer whipsaw entries) with
    sub-timeframe's drawdown protection (faster crash exits).
    """
    n = len(timestamps_5m)

    # Resample to daily
    daily_keys, daily_groups, daily_closes, daily_key_to_idx = _resample_to_tf(
        timestamps_5m, closes_5m, 1440,
    )
    daily_fast = compute_ema(daily_closes, fast_period)
    daily_slow = compute_ema(daily_closes, slow_period)

    # Resample to fine timeframe
    fine_keys, fine_groups, fine_closes, fine_key_to_idx = _resample_to_tf(
        timestamps_5m, closes_5m, fine_tf_minutes,
    )
    fine_fast = compute_ema(fine_closes, fast_period)
    fine_slow = compute_ema(fine_closes, slow_period)

    # Build per-bar lookups
    bar_daily_key = [None] * n
    for key, indices in daily_groups.items():
        for idx in indices:
            bar_daily_key[idx] = key

    bar_fine_key = [None] * n
    for key, indices in fine_groups.items():
        for idx in indices:
            bar_fine_key[idx] = key

    usdt = capital
    btc = 0.0
    holding = False
    entry_price = 0.0
    total_fees = 0.0
    num_trades = 0
    wins = 0

    equity_curve: list[float] = []
    peak_equity = capital
    max_dd = 0.0

    daily_bullish = False
    fine_bullish = False
    current_daily: str | None = None
    current_fine: str | None = None

    for i in range(warmup_bars, n):
        c = float(closes_5m[i])
        on = bool(gate_signal[i])

        # Update daily EMA state at day boundaries
        dk = bar_daily_key[i]
        if dk != current_daily:
            current_daily = dk
            didx = daily_key_to_idx.get(dk, -1)
            if didx > 0:
                f = daily_fast[didx - 1]
                s = daily_slow[didx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    daily_bullish = f > s

        # Update fine-TF EMA state at fine-TF boundaries
        fk = bar_fine_key[i]
        if fk != current_fine:
            current_fine = fk
            fidx = fine_key_to_idx.get(fk, -1)
            if fidx > 0:
                f = fine_fast[fidx - 1]
                s = fine_slow[fidx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    fine_bullish = f > s

        # ── Macro OFF: sell if holding ──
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

        # ── ON + holding: check for exit (fast exit on fine-TF bearish OR daily bearish) ──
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

        # ── ON + not holding + both bullish: enter ──
        elif on and not holding and daily_bullish and fine_bullish:
            fee = usdt * fee_rate
            total_fees += fee
            btc = (usdt - fee) / c
            usdt = 0.0
            holding = True
            entry_price = c

        # Track equity & drawdown
        equity = usdt + btc * c if holding else usdt
        equity_curve.append(equity)
        if equity > peak_equity:
            peak_equity = equity
        dd = (equity - peak_equity) / peak_equity * 100 if peak_equity > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    # Close out if still holding
    if holding:
        gross = btc * float(closes_5m[-1])
        fee = gross * fee_rate
        total_fees += fee
        usdt = gross - fee
        num_trades += 1
        if float(closes_5m[-1]) > entry_price:
            wins += 1

    final_eq = equity_curve[-1] if equity_curve else capital
    total_ret = (final_eq - capital) / capital * 100
    wr = (wins / num_trades * 100) if num_trades > 0 else 0.0

    fine_label = f"{fine_tf_minutes // 60}h" if fine_tf_minutes < 1440 else "daily"

    return StrategyResult(
        name=f"Hybrid daily+{fine_label}",
        params=f"{fast_period}/{slow_period} dir=daily timing={fine_label}",
        final_equity=round(final_eq, 2),
        total_return_pct=round(total_ret, 2),
        max_drawdown_pct=round(max_dd, 1),
        num_trades=num_trades,
        total_fees=round(total_fees, 2),
        win_rate=round(wr, 1),
        equity_curve=equity_curve,
    )


# ── Strategy 4b: Filtered Hybrid (daily + fine-TF + indicator filters) ─


def run_filtered_hybrid(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    gate_signal: np.ndarray,
    tf_indicators: dict[str, np.ndarray],
    tf_key_to_idx: dict[str, int],
    bar_fine_key: list[str | None],
    filters: list[tuple[str, str, float]],
    fast_period: int = 9,
    slow_period: int = 21,
    fine_tf_minutes: int = 720,
    capital: float = 1200.0,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,
    label: str = "",
) -> StrategyResult:
    """Hybrid EMA crossover with indicator entry filters.

    Same as run_ema_crossover_hybrid but adds indicator conditions at entry.
    Entry requires: macro ON + daily bullish + fine-TF bullish + ALL filters pass.
    Exit: either fine-TF bearish OR daily bearish (unchanged).

    Args:
        tf_indicators: dict of indicator arrays at the fine TF level.
        tf_key_to_idx: fine-TF period key -> index mapping.
        bar_fine_key: pre-built per-5m-bar fine-TF period key lookup.
        filters: list of (indicator_name, operator, threshold).
                 e.g. [("bb_position", ">", 0.85), ("rsi_slope_5", ">", 0)]
    """
    n = len(timestamps_5m)

    # Resample to daily for direction
    daily_keys, daily_groups, daily_closes, daily_key_to_idx = _resample_to_tf(
        timestamps_5m, closes_5m, 1440,
    )
    daily_fast = compute_ema(daily_closes, fast_period)
    daily_slow = compute_ema(daily_closes, slow_period)

    # Resample to fine TF for timing
    fine_keys, fine_groups, fine_closes, fine_key_to_idx_local = _resample_to_tf(
        timestamps_5m, closes_5m, fine_tf_minutes,
    )
    fine_fast = compute_ema(fine_closes, fast_period)
    fine_slow = compute_ema(fine_closes, slow_period)

    # Build daily per-bar lookup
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

    equity_curve: list[float] = []
    peak_equity = capital
    max_dd = 0.0

    daily_bullish = False
    fine_bullish = False
    current_daily: str | None = None
    current_fine: str | None = None

    for i in range(warmup_bars, n):
        c = float(closes_5m[i])
        on = bool(gate_signal[i])

        # Update daily EMA
        dk = bar_daily_key[i]
        if dk != current_daily:
            current_daily = dk
            didx = daily_key_to_idx.get(dk, -1)
            if didx > 0:
                f = daily_fast[didx - 1]
                s = daily_slow[didx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    daily_bullish = f > s

        # Update fine-TF EMA
        fk = bar_fine_key[i]
        if fk != current_fine:
            current_fine = fk
            fidx = fine_key_to_idx_local.get(fk, -1)
            if fidx > 0:
                f = fine_fast[fidx - 1]
                s = fine_slow[fidx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    fine_bullish = f > s

        # ── Macro OFF: sell ──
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

        # ── ON + holding + either bearish: fast exit ──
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

        # ── ON + both bullish + not holding: check filters then enter ──
        elif on and not holding and daily_bullish and fine_bullish:
            # Check indicator filters at previous fine-TF period
            fidx = tf_key_to_idx.get(fk, -1)
            check_idx = fidx - 1 if fidx > 0 else -1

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

        # Track equity & drawdown
        equity = usdt + btc * c if holding else usdt
        equity_curve.append(equity)
        if equity > peak_equity:
            peak_equity = equity
        dd = (equity - peak_equity) / peak_equity * 100 if peak_equity > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    # Close out
    if holding:
        gross = btc * float(closes_5m[-1])
        fee = gross * fee_rate
        total_fees += fee
        usdt = gross - fee
        num_trades += 1
        if float(closes_5m[-1]) > entry_price:
            wins += 1

    final_eq = equity_curve[-1] if equity_curve else capital
    total_ret = (final_eq - capital) / capital * 100
    wr = (wins / num_trades * 100) if num_trades > 0 else 0.0

    return StrategyResult(
        name=label or "Filtered Hybrid",
        params=label or "filtered",
        final_equity=round(final_eq, 2),
        total_return_pct=round(total_ret, 2),
        max_drawdown_pct=round(max_dd, 1),
        num_trades=num_trades,
        total_fees=round(total_fees, 2),
        win_rate=round(wr, 1),
        equity_curve=equity_curve,
    )


# ── OHLCV Resampler (for indicator computation at any timeframe) ──────


@dataclass
class TFData:
    """Full OHLCV resampled to any timeframe."""

    tf_keys: list[str]
    tf_groups: dict[str, list[int]]
    opens: np.ndarray
    highs: np.ndarray
    lows: np.ndarray
    closes: np.ndarray
    volumes: np.ndarray
    tf_key_to_idx: dict[str, int]


def resample_to_tf_ohlcv(
    timestamps_5m: np.ndarray,
    opens_5m: np.ndarray,
    highs_5m: np.ndarray,
    lows_5m: np.ndarray,
    closes_5m: np.ndarray,
    volumes_5m: np.ndarray,
    tf_minutes: int,
) -> TFData:
    """Resample 5m bars to any timeframe with full OHLCV."""
    n = len(timestamps_5m)
    tf_groups: dict[str, list[int]] = {}

    for i in range(n):
        ts = timestamps_5m[i]
        if isinstance(ts, np.datetime64):
            ts = ts.astype("datetime64[ms]").astype(datetime)
        total_minutes = ts.hour * 60 + ts.minute
        period_start = (total_minutes // tf_minutes) * tf_minutes
        period_key = f"{ts.strftime('%Y-%m-%d')}_{period_start:04d}"
        if period_key not in tf_groups:
            tf_groups[period_key] = []
        tf_groups[period_key].append(i)

    tf_keys = list(tf_groups.keys())
    n_tf = len(tf_keys)
    tf_opens = np.empty(n_tf, dtype=np.float64)
    tf_highs = np.empty(n_tf, dtype=np.float64)
    tf_lows = np.empty(n_tf, dtype=np.float64)
    tf_closes = np.empty(n_tf, dtype=np.float64)
    tf_volumes = np.empty(n_tf, dtype=np.float64)

    for j, key in enumerate(tf_keys):
        idx = tf_groups[key]
        tf_opens[j] = opens_5m[idx[0]]
        tf_highs[j] = np.max(highs_5m[idx])
        tf_lows[j] = np.min(lows_5m[idx])
        tf_closes[j] = closes_5m[idx[-1]]
        tf_volumes[j] = np.sum(volumes_5m[idx])

    return TFData(
        tf_keys=tf_keys,
        tf_groups=tf_groups,
        opens=tf_opens,
        highs=tf_highs,
        lows=tf_lows,
        closes=tf_closes,
        volumes=tf_volumes,
        tf_key_to_idx={k: j for j, k in enumerate(tf_keys)},
    )


# ── Strategy 5: EMA Crossover with configurable sub-timeframe ────────


def _resample_to_tf(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    tf_minutes: int,
) -> tuple[list[str], dict[str, list[int]], np.ndarray, dict[str, int]]:
    """Resample 5m bars to any timeframe (4h, 8h, 12h, daily).

    Groups 5m bars into tf_minutes-aligned periods from UTC midnight.

    Returns:
        tf_keys: ordered list of period keys
        tf_groups: period_key -> list of 5m bar indices
        tf_closes: close price of each period
        tf_key_to_idx: period_key -> index into tf arrays
    """
    n = len(timestamps_5m)
    tf_groups: dict[str, list[int]] = {}

    for i in range(n):
        ts = timestamps_5m[i]
        if isinstance(ts, np.datetime64):
            ts = ts.astype("datetime64[ms]").astype(datetime)
        total_minutes = ts.hour * 60 + ts.minute
        period_start = (total_minutes // tf_minutes) * tf_minutes
        period_key = f"{ts.strftime('%Y-%m-%d')}_{period_start:04d}"
        if period_key not in tf_groups:
            tf_groups[period_key] = []
        tf_groups[period_key].append(i)

    tf_keys = list(tf_groups.keys())
    n_tf = len(tf_keys)
    tf_closes = np.empty(n_tf, dtype=np.float64)
    for j, key in enumerate(tf_keys):
        tf_closes[j] = closes_5m[tf_groups[key][-1]]

    tf_key_to_idx = {k: j for j, k in enumerate(tf_keys)}
    return tf_keys, tf_groups, tf_closes, tf_key_to_idx


def run_ema_crossover_tf(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    gate_signal: np.ndarray,
    fast_period: int = 9,
    slow_period: int = 21,
    sub_tf_minutes: int = 1440,
    capital: float = 1200.0,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,
) -> StrategyResult:
    """EMA crossover with configurable sub-timeframe.

    Same logic as run_ema_crossover but resamples to any timeframe:
      - 240 = 4h (6 periods/day, checks every 4 hours)
      - 480 = 8h (3 periods/day)
      - 720 = 12h (2 periods/day)
      - 1440 = daily (current behavior)

    EMA 9/21 is computed on the resampled bars. Decisions are made at
    each period boundary using the PREVIOUS period's EMA values.
    """
    n = len(timestamps_5m)

    # Resample 5m to sub-timeframe
    tf_keys, tf_groups, tf_closes, tf_key_to_idx = _resample_to_tf(
        timestamps_5m, closes_5m, sub_tf_minutes,
    )

    # Compute EMAs on resampled data
    fast_ema = compute_ema(tf_closes, fast_period)
    slow_ema = compute_ema(tf_closes, slow_period)

    # Build per-bar period key lookup (avoid recomputing in loop)
    bar_period_key = [None] * n
    for key, indices in tf_groups.items():
        for idx in indices:
            bar_period_key[idx] = key

    usdt = capital
    btc = 0.0
    holding = False
    entry_price = 0.0
    total_fees = 0.0
    num_trades = 0
    wins = 0

    equity_curve: list[float] = []
    peak_equity = capital
    max_dd = 0.0

    bullish = False
    current_period: str | None = None

    for i in range(warmup_bars, n):
        c = float(closes_5m[i])
        on = bool(gate_signal[i])
        pk = bar_period_key[i]

        # Update EMA state at period boundaries
        if pk != current_period:
            current_period = pk
            pidx = tf_key_to_idx.get(pk, -1)
            if pidx > 0:
                f = fast_ema[pidx - 1]
                s = slow_ema[pidx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    bullish = f > s

        # Signal OFF: sell if holding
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

        # ON + bullish + not holding: buy
        elif on and bullish and not holding:
            fee = usdt * fee_rate
            total_fees += fee
            btc = (usdt - fee) / c
            usdt = 0.0
            holding = True
            entry_price = c

        # ON + bearish + holding: sell
        elif on and not bullish and holding:
            gross = btc * c
            fee = gross * fee_rate
            total_fees += fee
            usdt = gross - fee
            btc = 0.0
            holding = False
            num_trades += 1
            if c > entry_price:
                wins += 1

        # Track equity & drawdown
        equity = usdt + btc * c if holding else usdt
        equity_curve.append(equity)
        if equity > peak_equity:
            peak_equity = equity
        dd = (equity - peak_equity) / peak_equity * 100 if peak_equity > 0 else 0.0
        if dd < max_dd:
            max_dd = dd

    # Close out if still holding
    if holding:
        gross = btc * float(closes_5m[-1])
        fee = gross * fee_rate
        total_fees += fee
        usdt = gross - fee
        num_trades += 1
        if float(closes_5m[-1]) > entry_price:
            wins += 1

    final_eq = equity_curve[-1] if equity_curve else capital
    total_ret = (final_eq - capital) / capital * 100
    wr = (wins / num_trades * 100) if num_trades > 0 else 0.0

    tf_label = f"{sub_tf_minutes // 60}h" if sub_tf_minutes < 1440 else "daily"

    return StrategyResult(
        name=f"EMA Cross {tf_label}",
        params=f"{fast_period}/{slow_period} on {tf_label}",
        final_equity=round(final_eq, 2),
        total_return_pct=round(total_ret, 2),
        max_drawdown_pct=round(max_dd, 1),
        num_trades=num_trades,
        total_fees=round(total_fees, 2),
        win_rate=round(wr, 1),
        equity_curve=equity_curve,
    )

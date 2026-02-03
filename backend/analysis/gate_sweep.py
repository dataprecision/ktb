#!/usr/bin/env python3
"""
Gate Signal Sweep — BTC & ETH

Exhaustive search for optimal macro gate signal across:
  - 25 BTC cycle indicators (percentile thresholds)
  - Asset's own ema_spread (multiple thresholds + rolling windows)
  - Asset's own technical indicators (RSI, BB width, volume)

Train/test split to prevent overfitting:
  - Train: first 60% of data → find optimal parameters
  - Test:  last 40% of data → validate out-of-sample

Usage:
    cd backend && python -m analysis.gate_sweep
"""

import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

import asyncpg
import numpy as np

# ─────────────────────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────────────────────

# Train/test split
TRAIN_RATIO = 0.60  # first 60% for parameter optimization

# Strategy constants
BTC_STOP_PCT = 4.0
ETH_STOP_PCT = 7.0
TIME_EXIT_BARS = 10       # 5 days = 10 twelve-hour bars
TIME_EXIT_MIN_RET = 1.0   # +1% minimum within 5 days
BB_ENTRY_THRESHOLD = 0.85
FEE_PCT = 0.1             # 0.1% per side
INITIAL_EQUITY = 1200.0

INDICATOR_COLS = [
    "pi_cycle_ratio", "mayer_multiple", "two_year_ma_mult", "four_year_ma_mult",
    "rsi_22", "rainbow_band", "ann_ratio_3m", "golden_ratio_band",
    "mvrv_ratio", "mvrv_zscore", "nupl", "puell_multiple",
    "s2f_multiple", "exchange_netflow_pct", "thermocap_multiple", "exchange_supply_pct",
    "active_addr_mom", "addr_bal_growth", "hash_ribbon", "fee_multiple",
    "tx_momentum", "roi_1yr", "roi_30d", "vol_momentum", "nvm_ratio",
]

# Gate thresholds to sweep
EMA_SPREAD_THRESHOLDS = [-0.01, -0.005, -0.004, -0.003, -0.002, -0.001, 0.0, 0.001, 0.002, 0.005]
ROLLING_WINDOWS = [30, 60, 90, 120]
CYCLE_PCTILE_THRESHOLDS = [20, 30, 40, 50, 60, 70, 80]  # gate ON when indicator below X-th percentile


# ─────────────────────────────────────────────────────────────
# DB
# ─────────────────────────────────────────────────────────────

async def get_db_connection():
    db_url = os.environ.get("KTB_DB_URL", "postgresql://localhost:5432/ktb")
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    return await asyncpg.connect(db_url)


async def load_5m_candles(conn, symbol, start_date, end_date):
    rows = await conn.fetch(
        """SELECT timestamp, open, high, low, close, volume
           FROM candles WHERE symbol = $1 AND timeframe = '5m'
           AND timestamp >= $2 AND timestamp <= $3
           ORDER BY timestamp""",
        symbol, start_date, end_date,
    )
    if not rows:
        return None
    timestamps = [r["timestamp"] for r in rows]
    opens = np.array([float(r["open"]) for r in rows])
    highs = np.array([float(r["high"]) for r in rows])
    lows = np.array([float(r["low"]) for r in rows])
    closes = np.array([float(r["close"]) for r in rows])
    volumes = np.array([float(r["volume"]) for r in rows])
    print(f"  {symbol}: {len(rows):,} candles ({timestamps[0].date()} to {timestamps[-1].date()})")
    return timestamps, opens, highs, lows, closes, volumes


async def load_cycle_indicators(conn):
    cols = ", ".join(INDICATOR_COLS)
    rows = await conn.fetch(f"SELECT date, {cols} FROM cycle_indicators ORDER BY date")
    if not rows:
        return None, None
    dates = [r["date"] for r in rows]
    matrix = np.array([[float(r[c]) if r[c] is not None else np.nan
                         for c in INDICATOR_COLS] for r in rows])
    return dates, matrix


# ─────────────────────────────────────────────────────────────
# Resampling
# ─────────────────────────────────────────────────────────────

def resample_to_daily(timestamps, opens, highs, lows, closes, volumes):
    day_map = {}
    for i, ts in enumerate(timestamps):
        key = ts.strftime("%Y-%m-%d")
        if key not in day_map:
            day_map[key] = []
        day_map[key].append(i)

    sorted_days = sorted(day_map.keys())
    n = len(sorted_days)
    d_ts, d_o, d_h, d_l, d_c, d_v = [], np.empty(n), np.empty(n), np.empty(n), np.empty(n), np.empty(n)
    for di, day in enumerate(sorted_days):
        idxs = day_map[day]
        d_ts.append(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc))
        d_o[di] = opens[idxs[0]]
        d_h[di] = np.max(highs[idxs])
        d_l[di] = np.min(lows[idxs])
        d_c[di] = closes[idxs[-1]]
        d_v[di] = np.sum(volumes[idxs])
    return d_ts, d_o, d_h, d_l, d_c, d_v


def resample_to_12h(timestamps, opens, highs, lows, closes, volumes):
    period_map = {}
    for i, ts in enumerate(timestamps):
        period = 0 if ts.hour < 12 else 1
        key = (ts.strftime("%Y-%m-%d"), period)
        if key not in period_map:
            period_map[key] = []
        period_map[key].append(i)

    sorted_keys = sorted(period_map.keys())
    n = len(sorted_keys)
    h_ts, h_o, h_h, h_l, h_c, h_v = [], np.empty(n), np.empty(n), np.empty(n), np.empty(n), np.empty(n)
    for hi, key in enumerate(sorted_keys):
        idxs = period_map[key]
        day_str, period = key
        hour = 0 if period == 0 else 12
        h_ts.append(datetime.strptime(day_str, "%Y-%m-%d").replace(hour=hour, tzinfo=timezone.utc))
        h_o[hi] = opens[idxs[0]]
        h_h[hi] = np.max(highs[idxs])
        h_l[hi] = np.min(lows[idxs])
        h_c[hi] = closes[idxs[-1]]
        h_v[hi] = np.sum(volumes[idxs])
    return h_ts, h_o, h_h, h_l, h_c, h_v


# ─────────────────────────────────────────────────────────────
# Indicators (pure numpy)
# ─────────────────────────────────────────────────────────────

def ema_arr(closes, period):
    result = np.full_like(closes, np.nan)
    if len(closes) < period:
        return result
    alpha = 2.0 / (period + 1)
    result[period - 1] = np.mean(closes[:period])
    for i in range(period, len(closes)):
        result[i] = closes[i] * alpha + result[i - 1] * (1 - alpha)
    return result


def sma_arr(closes, period):
    result = np.full_like(closes, np.nan)
    for i in range(period - 1, len(closes)):
        result[i] = np.mean(closes[i - period + 1:i + 1])
    return result


def rolling_std_arr(closes, period):
    result = np.full_like(closes, np.nan)
    for i in range(period - 1, len(closes)):
        result[i] = np.std(closes[i - period + 1:i + 1], ddof=0)
    return result


def bb_position_arr(closes, period=20, num_std=2.0):
    mid = sma_arr(closes, period)
    std = rolling_std_arr(closes, period)
    upper = mid + num_std * std
    lower = mid - num_std * std
    width = upper - lower
    return np.where(width > 0, (closes - lower) / width, np.nan)


def compute_rsi(closes, period=14):
    result = np.full_like(closes, np.nan)
    deltas = np.diff(closes)
    if len(deltas) < period:
        return result
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])
    if avg_loss == 0:
        result[period] = 100.0
    else:
        result[period] = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            result[i + 1] = 100.0
        else:
            result[i + 1] = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    return result


def rolling_mean(arr, window):
    """Rolling mean with NaN handling."""
    result = np.full_like(arr, np.nan)
    for i in range(window - 1, len(arr)):
        vals = arr[i - window + 1:i + 1]
        valid = ~np.isnan(vals)
        if np.sum(valid) >= window // 2:
            result[i] = np.nanmean(vals)
    return result


# ─────────────────────────────────────────────────────────────
# Gate Signal Generators
# ─────────────────────────────────────────────────────────────

def make_ema_spread_gate(daily_closes, daily_ts, threshold, window):
    """Gate ON when ema_spread rolling avg > threshold."""
    ema9 = ema_arr(daily_closes, 9)
    ema21 = ema_arr(daily_closes, 21)
    spread = (ema9 - ema21) / np.where(ema21 != 0, ema21, np.nan)
    spread_smooth = rolling_mean(spread, window)

    gate = {}
    for i, ts in enumerate(daily_ts):
        key = ts.strftime("%Y-%m-%d")
        if not np.isnan(spread_smooth[i]):
            gate[key] = spread_smooth[i] > threshold
        else:
            gate[key] = False
    return gate


def make_cycle_indicator_gate(ind_dates, ind_matrix, col_idx, pctile_threshold, direction="below"):
    """Gate ON when cycle indicator is below (or above) percentile threshold.

    direction='below': gate ON when indicator percentile < threshold (early/mid cycle)
    direction='above': gate ON when indicator percentile > threshold
    """
    col = ind_matrix[:, col_idx]
    n = len(col)

    # Expanding percentile (only use data up to each day)
    pctiles = np.full(n, np.nan)
    for i in range(30, n):  # need at least 30 days of history
        past = col[:i + 1]
        valid = past[~np.isnan(past)]
        if len(valid) >= 20:
            val = col[i]
            if not np.isnan(val):
                pctiles[i] = np.sum(valid <= val) / len(valid) * 100.0

    gate = {}
    for i, d in enumerate(ind_dates):
        if hasattr(d, 'strftime'):
            key = d.strftime("%Y-%m-%d")
        else:
            key = str(d)
        if not np.isnan(pctiles[i]):
            if direction == "below":
                gate[key] = pctiles[i] < pctile_threshold
            else:
                gate[key] = pctiles[i] > pctile_threshold
        else:
            gate[key] = False
    return gate


def make_rsi_gate(daily_closes, daily_ts, threshold, window=14):
    """Gate ON when smoothed RSI > threshold (bullish momentum)."""
    rsi = compute_rsi(daily_closes, window)
    rsi_smooth = rolling_mean(rsi, 30)

    gate = {}
    for i, ts in enumerate(daily_ts):
        key = ts.strftime("%Y-%m-%d")
        if not np.isnan(rsi_smooth[i]):
            gate[key] = rsi_smooth[i] > threshold
        else:
            gate[key] = False
    return gate


def make_always_on_gate(daily_ts):
    """No gate — always ON (baseline)."""
    return {ts.strftime("%Y-%m-%d"): True for ts in daily_ts}


# ─────────────────────────────────────────────────────────────
# Trade Generator (generic — works for BTC or ETH)
# ─────────────────────────────────────────────────────────────

def generate_trades(asset_12h_ts, asset_12h_o, asset_12h_h, asset_12h_l, asset_12h_c,
                    asset_daily_ts, asset_daily_c, gate, stop_pct,
                    start_date=None, end_date=None):
    """Generate trades for any asset with given gate signal.

    Entry: gate ON + daily EMA9>EMA21 + 12h EMA9 crosses above EMA21 + BB>0.85
    Exit:  daily EMA9<EMA21 OR 12h EMA9<EMA21 OR stop OR time exit
    """
    n_12h = len(asset_12h_ts)

    # 12h indicators
    ema9_12h = ema_arr(asset_12h_c, 9)
    ema21_12h = ema_arr(asset_12h_c, 21)
    bb_pos_12h = bb_position_arr(asset_12h_c, 20, 2.0)

    # Daily indicators
    ema9_d = ema_arr(asset_daily_c, 9)
    ema21_d = ema_arr(asset_daily_c, 21)

    # Map daily → 12h
    daily_map = {}
    for i, ts in enumerate(asset_daily_ts):
        daily_map[ts.strftime("%Y-%m-%d")] = i

    d_ema9_at_12h = np.full(n_12h, np.nan)
    d_ema21_at_12h = np.full(n_12h, np.nan)
    for i, ts in enumerate(asset_12h_ts):
        key = ts.strftime("%Y-%m-%d")
        if key in daily_map:
            di = daily_map[key]
            d_ema9_at_12h[i] = ema9_d[di]
            d_ema21_at_12h[i] = ema21_d[di]
        elif i > 0:
            d_ema9_at_12h[i] = d_ema9_at_12h[i - 1]
            d_ema21_at_12h[i] = d_ema21_at_12h[i - 1]

    trades = []
    in_trade = False
    entry_price = 0.0
    entry_idx = 0
    entry_ts = None
    peak_price = 0.0
    bars_in_trade = 0

    for i in range(1, n_12h):
        ts = asset_12h_ts[i]

        # Apply date filter
        if start_date and ts < start_date:
            continue
        if end_date and ts > end_date:
            continue

        if any(np.isnan(x) for x in [ema9_12h[i], ema21_12h[i], bb_pos_12h[i],
                                       d_ema9_at_12h[i], d_ema21_at_12h[i]]):
            continue

        if in_trade:
            peak_price = max(peak_price, asset_12h_h[i])
            bars_in_trade += 1
            current_ret = (asset_12h_c[i] - entry_price) / entry_price * 100.0
            mae = (min(asset_12h_l[entry_idx:i + 1]) - entry_price) / entry_price * 100.0
            peak_ret = (peak_price - entry_price) / entry_price * 100.0

            # Stop loss
            stop_price = entry_price * (1 - stop_pct / 100.0)
            if asset_12h_l[i] <= stop_price:
                trades.append(_make_trade(entry_ts, entry_price, stop_price,
                    -stop_pct - 2 * FEE_PCT, peak_ret, min(mae, -stop_pct),
                    (ts - entry_ts).total_seconds() / 3600, "stop", "SL"))
                in_trade = False
                continue

            # Time exit
            if bars_in_trade >= TIME_EXIT_BARS and current_ret < TIME_EXIT_MIN_RET:
                cat = "W" if current_ret - 2 * FEE_PCT > 0 else "RL"
                trades.append(_make_trade(entry_ts, entry_price, asset_12h_c[i],
                    current_ret - 2 * FEE_PCT, peak_ret, mae,
                    (ts - entry_ts).total_seconds() / 3600, "time", cat))
                in_trade = False
                continue

            # EMA bearish cross
            if d_ema9_at_12h[i] < d_ema21_at_12h[i] or ema9_12h[i] < ema21_12h[i]:
                cat = "W" if current_ret - 2 * FEE_PCT > 0 else "RL"
                trades.append(_make_trade(entry_ts, entry_price, asset_12h_c[i],
                    current_ret - 2 * FEE_PCT, peak_ret, mae,
                    (ts - entry_ts).total_seconds() / 3600, "ema_cross", cat))
                in_trade = False
                continue
        else:
            day_key = ts.strftime("%Y-%m-%d")
            gate_on = gate.get(day_key, False)
            if not gate_on:
                continue

            daily_bull = d_ema9_at_12h[i] > d_ema21_at_12h[i]
            h12_bull = ema9_12h[i] > ema21_12h[i]
            bb_ok = bb_pos_12h[i] > BB_ENTRY_THRESHOLD

            prev_h12_bear = ema9_12h[i - 1] <= ema21_12h[i - 1]
            h12_cross = prev_h12_bear and h12_bull
            prev_daily_bear = d_ema9_at_12h[i - 1] <= d_ema21_at_12h[i - 1]
            daily_cross = prev_daily_bear and daily_bull

            if (h12_cross or daily_cross) and daily_bull and h12_bull and bb_ok:
                entry_price = asset_12h_c[i]
                entry_idx = i
                entry_ts = ts
                peak_price = asset_12h_h[i]
                bars_in_trade = 0
                in_trade = True

    return trades


def _make_trade(entry_ts, entry_price, exit_price, return_pct, peak_pct, mae_pct,
                hold_hours, exit_reason, category):
    return {
        "entry_date": entry_ts.strftime("%Y-%m-%d"),
        "entry_price": entry_price,
        "exit_price": exit_price,
        "return_pct": return_pct,
        "peak_pct": peak_pct,
        "mae_pct": mae_pct,
        "hold_hours": hold_hours,
        "exit_reason": exit_reason,
        "category": category,
    }


# ─────────────────────────────────────────────────────────────
# Equity Simulation
# ─────────────────────────────────────────────────────────────

def simulate(trades):
    """Quick equity sim — returns (return_pct, max_dd, ret_dd, sharpe, n_trades, win_rate)."""
    if not trades:
        return 0.0, 0.0, 0.0, 0.0, 0, 0.0
    equity = INITIAL_EQUITY
    peak_eq = equity
    max_dd = 0.0
    returns = []
    n_wins = 0

    for t in trades:
        pnl = equity * t["return_pct"] / 100.0
        equity += pnl
        returns.append(t["return_pct"])
        if t["return_pct"] > 0:
            n_wins += 1
        peak_eq = max(peak_eq, equity)
        dd = (equity - peak_eq) / peak_eq * 100.0
        if dd < max_dd:
            max_dd = dd

    total_ret = (equity - INITIAL_EQUITY) / INITIAL_EQUITY * 100.0
    ret_dd = abs(total_ret / max_dd) if max_dd != 0 else 0.0
    n = len(trades)
    wr = n_wins / n * 100.0 if n > 0 else 0.0
    r_arr = np.array(returns)
    sharpe = np.mean(r_arr) / np.std(r_arr) * np.sqrt(6) if len(r_arr) > 1 and np.std(r_arr) > 0 else 0.0
    return total_ret, max_dd, ret_dd, sharpe, n, wr


# ─────────────────────────────────────────────────────────────
# Main Sweep
# ─────────────────────────────────────────────────────────────

async def main():
    print("=" * 100)
    print("GATE SIGNAL SWEEP — BTC & ETH")
    print("=" * 100)
    print()

    conn = await get_db_connection()

    # Load data
    start = datetime(2017, 8, 17, tzinfo=timezone.utc)
    end = datetime(2026, 2, 1, tzinfo=timezone.utc)

    print("Loading 5m candles...")
    btc_data = await load_5m_candles(conn, "BTC/USDT", start, end)
    eth_data = await load_5m_candles(conn, "ETH/USDT", start, end)
    if not btc_data or not eth_data:
        print("ERROR: Missing candle data")
        await conn.close()
        return

    print("\nLoading cycle indicators...")
    ind_dates, ind_matrix = await load_cycle_indicators(conn)
    n_ind_days = len(ind_dates) if ind_dates else 0
    print(f"  {n_ind_days} days × {ind_matrix.shape[1] if ind_matrix is not None else 0} indicators")

    await conn.close()

    # Resample
    print("\nResampling...")
    btc_d_ts, btc_d_o, btc_d_h, btc_d_l, btc_d_c, btc_d_v = resample_to_daily(*btc_data)
    btc_h_ts, btc_h_o, btc_h_h, btc_h_l, btc_h_c, btc_h_v = resample_to_12h(*btc_data)
    eth_d_ts, eth_d_o, eth_d_h, eth_d_l, eth_d_c, eth_d_v = resample_to_daily(*eth_data)
    eth_h_ts, eth_h_o, eth_h_h, eth_h_l, eth_h_c, eth_h_v = resample_to_12h(*eth_data)
    print(f"  BTC: {len(btc_d_ts)} daily, {len(btc_h_ts)} 12h bars")
    print(f"  ETH: {len(eth_d_ts)} daily, {len(eth_h_ts)} 12h bars")

    # Train/test split date
    all_days = sorted(set(ts.strftime("%Y-%m-%d") for ts in btc_d_ts))
    split_idx = int(len(all_days) * TRAIN_RATIO)
    split_date_str = all_days[split_idx]
    split_date = datetime.strptime(split_date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    print(f"\n  Train: {all_days[0]} to {split_date_str} ({split_idx} days)")
    print(f"  Test:  {split_date_str} to {all_days[-1]} ({len(all_days) - split_idx} days)")

    # Run sweep for both assets
    for asset_name, stop_pct, h_ts, h_o, h_h, h_l, h_c, d_ts, d_c in [
        ("BTC", BTC_STOP_PCT, btc_h_ts, btc_h_o, btc_h_h, btc_h_l, btc_h_c, btc_d_ts, btc_d_c),
        ("ETH", ETH_STOP_PCT, eth_h_ts, eth_h_o, eth_h_h, eth_h_l, eth_h_c, eth_d_ts, eth_d_c),
    ]:
        print("\n" + "=" * 100)
        print(f"  {asset_name} GATE SWEEP (stop={stop_pct}%)")
        print("=" * 100)

        results = []

        # ── 1. No gate (baseline) ──
        gate = make_always_on_gate(d_ts)
        train_trades = generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct,
                                        end_date=split_date)
        test_trades = generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct,
                                       start_date=split_date)
        tr = simulate(train_trades)
        te = simulate(test_trades)
        results.append(("No gate (always ON)", tr, te))

        # ── 2. BTC ema_spread gates ──
        for window in ROLLING_WINDOWS:
            for thresh in EMA_SPREAD_THRESHOLDS:
                gate = make_ema_spread_gate(btc_d_c, btc_d_ts, thresh, window)
                train_trades = generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct,
                                                end_date=split_date)
                test_trades = generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct,
                                               start_date=split_date)
                tr = simulate(train_trades)
                te = simulate(test_trades)
                label = f"BTC ema_spread w={window} t={thresh}"
                results.append((label, tr, te))

        # ── 3. Asset's own ema_spread gates ──
        if asset_name == "ETH":
            for window in ROLLING_WINDOWS:
                for thresh in EMA_SPREAD_THRESHOLDS:
                    gate = make_ema_spread_gate(eth_d_c, eth_d_ts, thresh, window)
                    train_trades = generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct,
                                                    end_date=split_date)
                    test_trades = generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct,
                                                   start_date=split_date)
                    tr = simulate(train_trades)
                    te = simulate(test_trades)
                    label = f"ETH ema_spread w={window} t={thresh}"
                    results.append((label, tr, te))

        # ── 4. Cycle indicator gates ──
        if ind_dates is not None:
            for j, col_name in enumerate(INDICATOR_COLS):
                for pctile in CYCLE_PCTILE_THRESHOLDS:
                    gate = make_cycle_indicator_gate(ind_dates, ind_matrix, j, pctile, direction="below")
                    train_trades = generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct,
                                                    end_date=split_date)
                    test_trades = generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct,
                                                   start_date=split_date)
                    tr = simulate(train_trades)
                    te = simulate(test_trades)
                    label = f"{col_name} <p{pctile}"
                    results.append((label, tr, te))

        # ── 5. RSI gate on asset's own data ──
        for rsi_thresh in [40, 45, 50, 55, 60]:
            gate = make_rsi_gate(d_c, d_ts, rsi_thresh)
            train_trades = generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct,
                                            end_date=split_date)
            test_trades = generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct,
                                           start_date=split_date)
            tr = simulate(train_trades)
            te = simulate(test_trades)
            label = f"{asset_name} RSI30d > {rsi_thresh}"
            results.append((label, tr, te))

        # ── Sort by train Ret/DD and display ──
        # Filter: need at least 3 trades in both train and test
        valid = [(label, tr, te) for label, tr, te in results
                 if tr[4] >= 3 and te[4] >= 3]
        valid.sort(key=lambda x: x[1][2], reverse=True)  # sort by train Ret/DD

        print(f"\n  Total configs tested: {len(results)}")
        print(f"  Valid (≥3 trades each period): {len(valid)}")

        # Top 30
        n_show = min(30, len(valid))
        print(f"\n  TOP {n_show} BY TRAIN RET/DD")
        print(f"  {'':>3} {'Gate Signal':>40} | {'─── TRAIN ───':>46} | {'─── TEST ───':>46}")
        print(f"  {'':>3} {'':>40} | {'Ret%':>8} {'MaxDD':>7} {'Ret/DD':>7} {'Sharpe':>7} {'#':>4} {'WR':>5} | "
              f"{'Ret%':>8} {'MaxDD':>7} {'Ret/DD':>7} {'Sharpe':>7} {'#':>4} {'WR':>5}")
        print(f"  {'-'*3} {'-'*40}-+-{'-'*46}-+-{'-'*46}")

        for rank, (label, tr, te) in enumerate(valid[:n_show], 1):
            t_ret, t_dd, t_rd, t_sh, t_n, t_wr = tr
            e_ret, e_dd, e_rd, e_sh, e_n, e_wr = te
            # Flag if test validates train (test Ret/DD > 50% of train Ret/DD)
            validated = "✓" if e_rd > t_rd * 0.5 and e_ret > 0 else " "
            print(f"  {rank:>2}{validated} {label:>40} | "
                  f"{t_ret:>+7,.0f}% {t_dd:>6.1f}% {t_rd:>6.1f}x {t_sh:>6.2f} {t_n:>4} {t_wr:>4.0f}% | "
                  f"{e_ret:>+7,.0f}% {e_dd:>6.1f}% {e_rd:>6.1f}x {e_sh:>6.2f} {e_n:>4} {e_wr:>4.0f}%")

        # Also show: best by TEST Ret/DD (to find what actually generalizes)
        valid_by_test = sorted(valid, key=lambda x: x[2][2], reverse=True)
        print(f"\n  TOP {n_show} BY TEST RET/DD (what actually generalizes)")
        print(f"  {'':>3} {'Gate Signal':>40} | {'─── TRAIN ───':>46} | {'─── TEST ───':>46}")
        print(f"  {'':>3} {'':>40} | {'Ret%':>8} {'MaxDD':>7} {'Ret/DD':>7} {'Sharpe':>7} {'#':>4} {'WR':>5} | "
              f"{'Ret%':>8} {'MaxDD':>7} {'Ret/DD':>7} {'Sharpe':>7} {'#':>4} {'WR':>5}")
        print(f"  {'-'*3} {'-'*40}-+-{'-'*46}-+-{'-'*46}")

        for rank, (label, tr, te) in enumerate(valid_by_test[:n_show], 1):
            t_ret, t_dd, t_rd, t_sh, t_n, t_wr = tr
            e_ret, e_dd, e_rd, e_sh, e_n, e_wr = te
            validated = "✓" if e_rd > t_rd * 0.5 and e_ret > 0 else " "
            print(f"  {rank:>2}{validated} {label:>40} | "
                  f"{t_ret:>+7,.0f}% {t_dd:>6.1f}% {t_rd:>6.1f}x {t_sh:>6.2f} {t_n:>4} {t_wr:>4.0f}% | "
                  f"{e_ret:>+7,.0f}% {e_dd:>6.1f}% {e_rd:>6.1f}x {e_sh:>6.2f} {e_n:>4} {e_wr:>4.0f}%")

        # Find configs that are good in BOTH train AND test
        print(f"\n  ROBUST CONFIGS (top 10 train Ret/DD that also test Ret/DD > 50% of train)")
        robust = [(label, tr, te) for label, tr, te in valid
                  if te[2] > tr[2] * 0.5 and te[0] > 0 and tr[0] > 0]
        robust.sort(key=lambda x: x[1][2], reverse=True)

        if not robust:
            print("  NONE — no configs maintain >50% of train Ret/DD on test data.")
        else:
            for rank, (label, tr, te) in enumerate(robust[:10], 1):
                t_ret, t_dd, t_rd, t_sh, t_n, t_wr = tr
                e_ret, e_dd, e_rd, e_sh, e_n, e_wr = te
                print(f"  {rank:>2}✓ {label:>40} | "
                      f"Train: {t_ret:>+7,.0f}% {t_dd:>5.1f}% {t_rd:>5.1f}x #{t_n} | "
                      f"Test: {e_ret:>+7,.0f}% {e_dd:>5.1f}% {e_rd:>5.1f}x #{e_n}")

    print("\n" + "=" * 100)
    print("DONE")
    print("=" * 100)


if __name__ == "__main__":
    asyncio.run(main())

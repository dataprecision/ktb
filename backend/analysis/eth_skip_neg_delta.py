#!/usr/bin/env python3
"""
ETH Trade Generation + Skip-Neg-Delta Analysis (Out-of-Sample)

1. Generates ETH trades from 5m candles using the same strategy:
   - BTC macro gate (ema_spread 90d avg > -0.002)
   - ETH EMA 9/21 (hybrid daily + 12h)
   - ETH BB > 0.85
   - Fixed 7% stop, 5-day time exit

2. Applies BTC-derived skip-neg-delta filter (out-of-sample test)

3. Layers ETH-specific indicator deltas on top

Usage:
    cd backend && python -m analysis.eth_skip_neg_delta
"""

import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

import asyncpg
import numpy as np

# ─────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────

STOP_PCT = 7.0          # Fixed 7% stop for ETH
TIME_EXIT_BARS = 10     # 5 days = 10 twelve-hour bars
TIME_EXIT_MIN_RET = 1.0 # Must make +1% within 5 days or exit
BB_THRESHOLD = 0.85
GATE_THRESHOLD = -0.002
FEE_PCT = 0.1           # 0.1% per side
INITIAL_EQUITY = 1200.0

INDICATOR_COLS = [
    "pi_cycle_ratio", "mayer_multiple", "two_year_ma_mult", "four_year_ma_mult",
    "rsi_22", "rainbow_band", "ann_ratio_3m", "golden_ratio_band",
    "mvrv_ratio", "mvrv_zscore", "nupl", "puell_multiple",
    "s2f_multiple", "exchange_netflow_pct", "thermocap_multiple", "exchange_supply_pct",
    "active_addr_mom", "addr_bal_growth", "hash_ribbon", "fee_multiple",
    "tx_momentum", "roi_1yr", "roi_30d", "vol_momentum", "nvm_ratio",
]


# ─────────────────────────────────────────────────────────────
# DB + Data Loading
# ─────────────────────────────────────────────────────────────

async def get_db_connection():
    db_url = os.environ.get("KTB_DB_URL", "postgresql://localhost:5432/ktb")
    db_url = db_url.replace("postgresql+asyncpg://", "postgresql://")
    return await asyncpg.connect(db_url)


async def load_5m_candles(conn, symbol, start_date, end_date):
    """Load 5m candles from DB, return as numpy arrays."""
    rows = await conn.fetch(
        """SELECT timestamp, open, high, low, close, volume
           FROM candles
           WHERE symbol = $1 AND timeframe = '5m'
             AND timestamp >= $2 AND timestamp <= $3
           ORDER BY timestamp""",
        symbol, start_date, end_date,
    )
    if not rows:
        return None
    n = len(rows)
    timestamps = [r["timestamp"] for r in rows]
    opens = np.array([float(r["open"]) for r in rows])
    highs = np.array([float(r["high"]) for r in rows])
    lows = np.array([float(r["low"]) for r in rows])
    closes = np.array([float(r["close"]) for r in rows])
    volumes = np.array([float(r["volume"]) for r in rows])
    print(f"  {symbol}: loaded {n:,} 5m candles ({timestamps[0].date()} to {timestamps[-1].date()})")
    return timestamps, opens, highs, lows, closes, volumes


async def load_cycle_indicators(conn):
    """Load all cycle indicators from DB."""
    cols = ", ".join(INDICATOR_COLS)
    rows = await conn.fetch(
        f"SELECT date, {cols} FROM cycle_indicators ORDER BY date"
    )
    if not rows:
        return None, None
    dates = [r["date"] for r in rows]
    matrix = np.array([[float(r[c]) if r[c] is not None else np.nan
                         for c in INDICATOR_COLS] for r in rows])
    return dates, matrix


# ─────────────────────────────────────────────────────────────
# Resampling 5m → daily and 12h
# ─────────────────────────────────────────────────────────────

def resample_to_daily(timestamps, opens, highs, lows, closes, volumes):
    """Resample 5m candles to daily OHLCV."""
    day_map = {}
    for i, ts in enumerate(timestamps):
        day_key = ts.strftime("%Y-%m-%d")
        if day_key not in day_map:
            day_map[day_key] = []
        day_map[day_key].append(i)

    sorted_days = sorted(day_map.keys())
    n = len(sorted_days)
    d_ts = []
    d_o = np.empty(n)
    d_h = np.empty(n)
    d_l = np.empty(n)
    d_c = np.empty(n)
    d_v = np.empty(n)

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
    """Resample 5m candles to 12h OHLCV (00:00-11:55 and 12:00-23:55 UTC)."""
    period_map = {}
    for i, ts in enumerate(timestamps):
        period = 0 if ts.hour < 12 else 1
        key = (ts.strftime("%Y-%m-%d"), period)
        if key not in period_map:
            period_map[key] = []
        period_map[key].append(i)

    sorted_keys = sorted(period_map.keys())
    n = len(sorted_keys)
    h_ts = []
    h_o = np.empty(n)
    h_h = np.empty(n)
    h_l = np.empty(n)
    h_c = np.empty(n)
    h_v = np.empty(n)

    for hi, key in enumerate(sorted_keys):
        idxs = period_map[key]
        day_str, period = key
        hour = 0 if period == 0 else 12
        h_ts.append(datetime.strptime(day_str, "%Y-%m-%d").replace(
            hour=hour, tzinfo=timezone.utc))
        h_o[hi] = opens[idxs[0]]
        h_h[hi] = np.max(highs[idxs])
        h_l[hi] = np.min(lows[idxs])
        h_c[hi] = closes[idxs[-1]]
        h_v[hi] = np.sum(volumes[idxs])

    return h_ts, h_o, h_h, h_l, h_c, h_v


# ─────────────────────────────────────────────────────────────
# Technical Indicators (pure numpy)
# ─────────────────────────────────────────────────────────────

def ema(closes, period):
    """Exponential moving average."""
    result = np.full_like(closes, np.nan)
    alpha = 2.0 / (period + 1)
    result[period - 1] = np.mean(closes[:period])
    for i in range(period, len(closes)):
        result[i] = closes[i] * alpha + result[i - 1] * (1 - alpha)
    return result


def sma(closes, period):
    """Simple moving average."""
    result = np.full_like(closes, np.nan)
    for i in range(period - 1, len(closes)):
        result[i] = np.mean(closes[i - period + 1:i + 1])
    return result


def rolling_std(closes, period):
    """Rolling standard deviation."""
    result = np.full_like(closes, np.nan)
    for i in range(period - 1, len(closes)):
        result[i] = np.std(closes[i - period + 1:i + 1], ddof=0)
    return result


def bb_position(closes, period=20, num_std=2.0):
    """Bollinger Band position: (close - lower) / (upper - lower)."""
    mid = sma(closes, period)
    std = rolling_std(closes, period)
    upper = mid + num_std * std
    lower = mid - num_std * std
    width = upper - lower
    pos = np.where(width > 0, (closes - lower) / width, np.nan)
    return pos


def compute_rsi(closes, period=14):
    """RSI indicator."""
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


# ─────────────────────────────────────────────────────────────
# BTC Macro Gate
# ─────────────────────────────────────────────────────────────

def compute_btc_gate(btc_daily_closes, btc_daily_ts):
    """Compute BTC macro gate: ema_spread 90d avg > -0.002.

    Returns dict mapping date string → bool (gate ON/OFF).
    """
    ema9 = ema(btc_daily_closes, 9)
    ema21 = ema(btc_daily_closes, 21)
    spread = (ema9 - ema21) / ema21

    # 90-day rolling average of spread
    spread_90 = np.full_like(spread, np.nan)
    for i in range(89, len(spread)):
        vals = spread[i - 89:i + 1]
        valid = ~np.isnan(vals)
        if np.sum(valid) >= 45:
            spread_90[i] = np.nanmean(vals)

    gate = {}
    for i, ts in enumerate(btc_daily_ts):
        day_key = ts.strftime("%Y-%m-%d")
        if not np.isnan(spread_90[i]):
            gate[day_key] = spread_90[i] > GATE_THRESHOLD
        else:
            gate[day_key] = False
    return gate


# ─────────────────────────────────────────────────────────────
# ETH Trade Generator
# ─────────────────────────────────────────────────────────────

def generate_eth_trades(eth_12h_ts, eth_12h_o, eth_12h_h, eth_12h_l, eth_12h_c,
                         eth_daily_ts, eth_daily_c, btc_gate):
    """Generate ETH trades using the full strategy stack.

    Entry: BTC gate ON + ETH daily EMA9>EMA21 + ETH 12h EMA9>EMA21 + BB>0.85
    Exit:  ETH daily EMA9<EMA21 OR ETH 12h bearish cross OR 7% stop OR time exit
    """
    n_12h = len(eth_12h_ts)

    # Compute ETH 12h indicators
    ema9_12h = ema(eth_12h_c, 9)
    ema21_12h = ema(eth_12h_c, 21)
    bb_pos_12h = bb_position(eth_12h_c, 20, 2.0)

    # Compute ETH daily indicators
    ema9_d = ema(eth_daily_c, 9)
    ema21_d = ema(eth_daily_c, 21)

    # Map daily values to 12h bars (each 12h bar gets most recent daily value)
    daily_map = {}
    for i, ts in enumerate(eth_daily_ts):
        daily_map[ts.strftime("%Y-%m-%d")] = i

    daily_ema9_at_12h = np.full(n_12h, np.nan)
    daily_ema21_at_12h = np.full(n_12h, np.nan)
    for i, ts in enumerate(eth_12h_ts):
        day_key = ts.strftime("%Y-%m-%d")
        if day_key in daily_map:
            di = daily_map[day_key]
            daily_ema9_at_12h[i] = ema9_d[di]
            daily_ema21_at_12h[i] = ema21_d[di]
        elif i > 0:
            daily_ema9_at_12h[i] = daily_ema9_at_12h[i - 1]
            daily_ema21_at_12h[i] = daily_ema21_at_12h[i - 1]

    # Generate trades
    trades = []
    in_trade = False
    entry_price = 0.0
    entry_idx = 0
    entry_ts = None
    peak_price = 0.0
    bars_in_trade = 0

    for i in range(1, n_12h):
        if any(np.isnan(x) for x in [ema9_12h[i], ema21_12h[i], bb_pos_12h[i],
                                       daily_ema9_at_12h[i], daily_ema21_at_12h[i]]):
            continue

        if in_trade:
            # Track peak
            peak_price = max(peak_price, eth_12h_h[i])
            bars_in_trade += 1
            current_ret = (eth_12h_c[i] - entry_price) / entry_price * 100.0
            mae = (min(eth_12h_l[entry_idx:i + 1]) - entry_price) / entry_price * 100.0
            peak_ret = (peak_price - entry_price) / entry_price * 100.0

            # Check stop loss
            intra_low = eth_12h_l[i]
            stop_price = entry_price * (1 - STOP_PCT / 100.0)
            if intra_low <= stop_price:
                exit_ret = -STOP_PCT
                exit_ts = eth_12h_ts[i]
                hold_hours = (exit_ts - entry_ts).total_seconds() / 3600
                trades.append({
                    "entry_date": entry_ts.strftime("%Y-%m-%d"),
                    "entry_price": entry_price,
                    "exit_price": stop_price,
                    "return_pct": exit_ret - 2 * FEE_PCT,
                    "peak_pct": peak_ret,
                    "mae_pct": min(mae, -STOP_PCT),
                    "hold_hours": hold_hours,
                    "exit_reason": "stop",
                    "category": "SL",
                })
                in_trade = False
                continue

            # Check time exit (5 days = 10 bars, need +1%)
            if bars_in_trade >= TIME_EXIT_BARS and current_ret < TIME_EXIT_MIN_RET:
                exit_ret = current_ret
                exit_ts = eth_12h_ts[i]
                hold_hours = (exit_ts - entry_ts).total_seconds() / 3600
                cat = "W" if exit_ret > 0 else "RL"
                trades.append({
                    "entry_date": entry_ts.strftime("%Y-%m-%d"),
                    "entry_price": entry_price,
                    "exit_price": eth_12h_c[i],
                    "return_pct": exit_ret - 2 * FEE_PCT,
                    "peak_pct": peak_ret,
                    "mae_pct": mae,
                    "hold_hours": hold_hours,
                    "exit_reason": "time",
                    "category": cat,
                })
                in_trade = False
                continue

            # Check EMA bearish cross (either timeframe)
            daily_bearish = daily_ema9_at_12h[i] < daily_ema21_at_12h[i]
            h12_bearish = ema9_12h[i] < ema21_12h[i]
            if daily_bearish or h12_bearish:
                exit_ret = current_ret
                exit_ts = eth_12h_ts[i]
                hold_hours = (exit_ts - entry_ts).total_seconds() / 3600
                cat = "W" if exit_ret > 0 else "RL"
                trades.append({
                    "entry_date": entry_ts.strftime("%Y-%m-%d"),
                    "entry_price": entry_price,
                    "exit_price": eth_12h_c[i],
                    "return_pct": exit_ret - 2 * FEE_PCT,
                    "peak_pct": peak_ret,
                    "mae_pct": mae,
                    "hold_hours": hold_hours,
                    "exit_reason": "ema_cross",
                    "category": cat,
                })
                in_trade = False
                continue

        else:
            # Check entry conditions
            day_key = eth_12h_ts[i].strftime("%Y-%m-%d")
            gate_on = btc_gate.get(day_key, False)
            if not gate_on:
                continue

            daily_bullish = daily_ema9_at_12h[i] > daily_ema21_at_12h[i]
            h12_bullish = ema9_12h[i] > ema21_12h[i]
            bb_ok = bb_pos_12h[i] > BB_THRESHOLD

            # Need crossover on 12h (prev bar was bearish, now bullish) while daily aligned
            prev_h12_bearish = ema9_12h[i - 1] <= ema21_12h[i - 1]
            h12_cross = prev_h12_bearish and h12_bullish

            # Also allow re-entry if daily just turned bullish while 12h already bullish
            prev_daily_bearish = daily_ema9_at_12h[i - 1] <= daily_ema21_at_12h[i - 1]
            daily_cross = prev_daily_bearish and daily_bullish

            if (h12_cross or daily_cross) and daily_bullish and h12_bullish and bb_ok:
                entry_price = eth_12h_c[i]
                entry_idx = i
                entry_ts = eth_12h_ts[i]
                peak_price = eth_12h_h[i]
                bars_in_trade = 0
                in_trade = True

    return trades


# ─────────────────────────────────────────────────────────────
# Analysis: Apply Skip-Neg-Delta + ETH-Specific Features
# ─────────────────────────────────────────────────────────────

def match_trades_to_indicators(trades, ind_dates, ind_matrix):
    """Match each trade entry date to the nearest indicator row."""
    date_to_idx = {}
    for i, d in enumerate(ind_dates):
        if hasattr(d, 'strftime'):
            date_to_idx[d.strftime("%Y-%m-%d")] = i
        else:
            date_to_idx[str(d)] = i

    trade_indices = []
    matched = 0
    for t in trades:
        entry = t["entry_date"]
        # Try exact match first, then +/- 1 day
        idx = date_to_idx.get(entry)
        if idx is None:
            dt = datetime.strptime(entry, "%Y-%m-%d")
            for offset in [1, -1, 2, -2]:
                alt = (dt + timedelta(days=offset)).strftime("%Y-%m-%d")
                idx = date_to_idx.get(alt)
                if idx is not None:
                    break
        trade_indices.append(idx)
        if idx is not None:
            matched += 1
    return trade_indices, matched


def compute_delta_scores(ind_matrix, trade_indices, n_days):
    """Compute 14-day delta for each indicator at each trade entry.

    Returns array of mean deltas per trade (same logic as BTC analysis).
    """
    n_ind = ind_matrix.shape[1]
    delta_14 = np.full((n_days, n_ind), np.nan)
    for j in range(n_ind):
        col = ind_matrix[:, j]
        for i in range(14, n_days):
            if not np.isnan(col[i]) and not np.isnan(col[i - 14]):
                delta_14[i, j] = col[i] - col[i - 14]

    trade_delta_scores = []
    for ti in trade_indices:
        if ti is not None and ti < n_days:
            row = delta_14[ti]
            valid = ~np.isnan(row)
            if np.sum(valid) > 5:
                trade_delta_scores.append(np.nanmean(row))
            else:
                trade_delta_scores.append(np.nan)
        else:
            trade_delta_scores.append(np.nan)
    return np.array(trade_delta_scores)


def compute_eth_specific_features(eth_12h_c, eth_12h_v, eth_12h_ts, trades):
    """Compute ETH-specific technical features at each trade entry.

    Features:
    - 14-bar price ROC (rate of change)
    - BB position 14-bar delta
    - RSI 14-bar delta
    - Volume momentum (14-bar volume SMA ratio)
    """
    bb_pos = bb_position(eth_12h_c, 20, 2.0)
    rsi_vals = compute_rsi(eth_12h_c, 14)
    vol_sma = sma(eth_12h_v, 20)

    # Build timestamp lookup
    ts_to_idx = {}
    for i, ts in enumerate(eth_12h_ts):
        # Map date+period to index
        key = ts.strftime("%Y-%m-%d") + ("_0" if ts.hour < 12 else "_1")
        ts_to_idx[key] = i
        # Also map just date to the last 12h bar of that day
        ts_to_idx[ts.strftime("%Y-%m-%d")] = i

    features = []
    for t in trades:
        entry_date = t["entry_date"]
        idx = ts_to_idx.get(entry_date)
        if idx is not None and idx >= 14:
            price_roc = (eth_12h_c[idx] - eth_12h_c[idx - 14]) / eth_12h_c[idx - 14] * 100
            bb_delta = bb_pos[idx] - bb_pos[idx - 14] if not np.isnan(bb_pos[idx]) and not np.isnan(bb_pos[idx - 14]) else np.nan
            rsi_delta = rsi_vals[idx] - rsi_vals[idx - 14] if not np.isnan(rsi_vals[idx]) and not np.isnan(rsi_vals[idx - 14]) else np.nan
            vol_ratio = eth_12h_v[idx] / vol_sma[idx] if not np.isnan(vol_sma[idx]) and vol_sma[idx] > 0 else np.nan
            features.append({
                "price_roc_14": price_roc,
                "bb_delta_14": bb_delta,
                "rsi_delta_14": rsi_delta,
                "vol_ratio": vol_ratio,
            })
        else:
            features.append({
                "price_roc_14": np.nan,
                "bb_delta_14": np.nan,
                "rsi_delta_14": np.nan,
                "vol_ratio": np.nan,
            })
    return features


# ─────────────────────────────────────────────────────────────
# Equity Simulation
# ─────────────────────────────────────────────────────────────

def simulate_equity(trades, skip_mask=None, label="Strategy"):
    """Simulate compounding equity through trades.

    Args:
        trades: list of trade dicts
        skip_mask: boolean array, True = skip this trade
    Returns dict with metrics.
    """
    equity = INITIAL_EQUITY
    peak_eq = equity
    max_dd = 0.0
    returns = []
    n_trades = 0
    n_wins = 0
    equity_curve = [equity]

    for i, t in enumerate(trades):
        if skip_mask is not None and skip_mask[i]:
            equity_curve.append(equity)
            continue
        ret_pct = t["return_pct"]
        pnl = equity * ret_pct / 100.0
        equity += pnl
        equity_curve.append(equity)
        returns.append(ret_pct)
        n_trades += 1
        if ret_pct > 0:
            n_wins += 1
        peak_eq = max(peak_eq, equity)
        dd = (equity - peak_eq) / peak_eq * 100.0
        if dd < max_dd:
            max_dd = dd

    total_ret = (equity - INITIAL_EQUITY) / INITIAL_EQUITY * 100.0
    wr = n_wins / n_trades * 100.0 if n_trades > 0 else 0.0
    ret_dd = abs(total_ret / max_dd) if max_dd != 0 else 0.0

    # Sharpe (annualized, ~6 trades/yr over 8 yrs)
    if len(returns) > 1:
        r_arr = np.array(returns)
        sharpe = np.mean(r_arr) / np.std(r_arr) * np.sqrt(6) if np.std(r_arr) > 0 else 0.0
    else:
        sharpe = 0.0

    return {
        "label": label,
        "return_pct": total_ret,
        "max_dd": max_dd,
        "ret_dd": ret_dd,
        "sharpe": sharpe,
        "win_rate": wr,
        "n_trades": n_trades,
        "n_skipped": sum(skip_mask) if skip_mask is not None else 0,
        "final_equity": equity,
        "equity_curve": equity_curve,
    }


# ─────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────

async def main():
    print("=" * 80)
    print("ETH TRADE GENERATION + SKIP-NEG-DELTA ANALYSIS")
    print("=" * 80)
    print()
    print("Strategy: BTC gate (-0.002) + ETH EMA 9/21 hybrid + BB>0.85 + 7% stop + 5d time exit")
    print()

    conn = await get_db_connection()

    # ── Step 1: Load 5m candles ──
    print("Step 1: Loading 5m candles...")
    # Use 2017-08-17 to 2026-01-31 (full range)
    start = datetime(2017, 8, 17, tzinfo=timezone.utc)
    end = datetime(2026, 2, 1, tzinfo=timezone.utc)

    btc_data = await load_5m_candles(conn, "BTC/USDT", start, end)
    eth_data = await load_5m_candles(conn, "ETH/USDT", start, end)

    if btc_data is None or eth_data is None:
        print("ERROR: Missing candle data")
        await conn.close()
        return

    btc_ts, btc_o, btc_h, btc_l, btc_c, btc_v = btc_data
    eth_ts, eth_o, eth_h, eth_l, eth_c, eth_v = eth_data

    # ── Step 2: Resample ──
    print("\nStep 2: Resampling to daily and 12h...")
    btc_d_ts, btc_d_o, btc_d_h, btc_d_l, btc_d_c, btc_d_v = resample_to_daily(
        btc_ts, btc_o, btc_h, btc_l, btc_c, btc_v)
    eth_d_ts, eth_d_o, eth_d_h, eth_d_l, eth_d_c, eth_d_v = resample_to_daily(
        eth_ts, eth_o, eth_h, eth_l, eth_c, eth_v)
    eth_h_ts, eth_h_o, eth_h_h, eth_h_l, eth_h_c, eth_h_v = resample_to_12h(
        eth_ts, eth_o, eth_h, eth_l, eth_c, eth_v)

    print(f"  BTC daily: {len(btc_d_ts)} bars ({btc_d_ts[0].date()} to {btc_d_ts[-1].date()})")
    print(f"  ETH daily: {len(eth_d_ts)} bars ({eth_d_ts[0].date()} to {eth_d_ts[-1].date()})")
    print(f"  ETH 12h:   {len(eth_h_ts)} bars ({eth_h_ts[0].date()} to {eth_h_ts[-1].date()})")

    # ── Step 3: Compute BTC macro gate ──
    print("\nStep 3: Computing BTC macro gate...")
    btc_gate = compute_btc_gate(btc_d_c, btc_d_ts)
    gate_on_days = sum(1 for v in btc_gate.values() if v)
    print(f"  Gate ON: {gate_on_days}/{len(btc_gate)} days ({gate_on_days/len(btc_gate)*100:.0f}%)")

    # ── Step 4: Generate ETH trades ──
    print("\nStep 4: Generating ETH trades...")
    trades = generate_eth_trades(
        eth_h_ts, eth_h_o, eth_h_h, eth_h_l, eth_h_c,
        eth_d_ts, eth_d_c, btc_gate)

    n_trades = len(trades)
    n_w = sum(1 for t in trades if t["category"] == "W")
    n_rl = sum(1 for t in trades if t["category"] == "RL")
    n_sl = sum(1 for t in trades if t["category"] == "SL")
    print(f"  Generated {n_trades} ETH trades: {n_w} W, {n_rl} RL, {n_sl} SL")

    if n_trades == 0:
        print("ERROR: No trades generated. Check strategy logic.")
        await conn.close()
        return

    # Print trade table
    print(f"\n  {'#':>3} | {'Entry Date':>12} | {'Entry $':>8} | {'Ret%':>7} | {'Peak%':>7} | "
          f"{'MAE%':>7} | {'Hold':>6} | {'Exit':>10} | {'Cat':>3}")
    print(f"  {'-'*3}-+-{'-'*12}-+-{'-'*8}-+-{'-'*7}-+-{'-'*7}-+-{'-'*7}-+-{'-'*6}-+-{'-'*10}-+-{'-'*3}")
    for i, t in enumerate(trades):
        hold_days = t["hold_hours"] / 24
        print(f"  {i+1:3d} | {t['entry_date']:>12} | ${t['entry_price']:>7,.0f} | "
              f"{t['return_pct']:>+6.1f}% | {t['peak_pct']:>+6.1f}% | "
              f"{t['mae_pct']:>+6.1f}% | {hold_days:>5.1f}d | {t['exit_reason']:>10} | "
              f"{t['category']:>3}")

    # Summary stats
    avg_w_ret = np.mean([t["return_pct"] for t in trades if t["category"] == "W"]) if n_w > 0 else 0
    avg_l_ret = np.mean([t["return_pct"] for t in trades if t["category"] != "W"])
    print(f"\n  Avg winner: {avg_w_ret:+.1f}% (n={n_w}) | Avg loser: {avg_l_ret:+.1f}% (n={n_rl+n_sl})")
    print(f"  Win rate: {n_w/n_trades*100:.1f}%")

    # ── Step 5: Baseline equity sim ──
    print("\n" + "=" * 80)
    print("BASELINE ETH STRATEGY PERFORMANCE")
    print("=" * 80)
    baseline = simulate_equity(trades, label="ETH Baseline")
    print(f"  Return: {baseline['return_pct']:+,.0f}%")
    print(f"  MaxDD:  {baseline['max_dd']:.1f}%")
    print(f"  Ret/DD: {baseline['ret_dd']:.1f}x")
    print(f"  Sharpe: {baseline['sharpe']:.2f}")
    print(f"  WR:     {baseline['win_rate']:.1f}% ({baseline['n_trades']} trades)")
    print(f"  Final:  ${baseline['final_equity']:,.0f}")

    # ── Step 6: Load cycle indicators + compute BTC delta scores ──
    print("\n" + "=" * 80)
    print("APPLYING BTC SKIP-NEG-DELTA FILTER (Out-of-Sample)")
    print("=" * 80)

    print("\nStep 6: Loading BTC cycle indicators...")
    ind_dates, ind_matrix = await load_cycle_indicators(conn)
    if ind_dates is None:
        print("  WARNING: No cycle indicators in DB. Skipping delta analysis.")
        await conn.close()
        return

    n_days = len(ind_dates)
    print(f"  Loaded {n_days} days × {ind_matrix.shape[1]} indicators")

    trade_indices, matched = match_trades_to_indicators(trades, ind_dates, ind_matrix)
    print(f"  Matched {matched}/{n_trades} ETH trades to indicator data")

    print("\nStep 7: Computing BTC 14d indicator deltas at ETH entry dates...")
    btc_delta_scores = compute_delta_scores(ind_matrix, trade_indices, n_days)

    # Show delta scores per trade
    n_neg = sum(1 for ds in btc_delta_scores if not np.isnan(ds) and ds < 0)
    n_pos = sum(1 for ds in btc_delta_scores if not np.isnan(ds) and ds >= 0)
    n_nan = sum(1 for ds in btc_delta_scores if np.isnan(ds))
    print(f"  BTC delta scores: {n_pos} positive, {n_neg} negative, {n_nan} missing")

    # Show W/L split
    w_deltas = [btc_delta_scores[i] for i in range(n_trades)
                if trades[i]["category"] == "W" and not np.isnan(btc_delta_scores[i])]
    l_deltas = [btc_delta_scores[i] for i in range(n_trades)
                if trades[i]["category"] != "W" and not np.isnan(btc_delta_scores[i])]
    if w_deltas and l_deltas:
        print(f"  W avg delta: {np.mean(w_deltas):+.4f} (n={len(w_deltas)})")
        print(f"  L avg delta: {np.mean(l_deltas):+.4f} (n={len(l_deltas)})")
        print(f"  Gap: {np.mean(w_deltas) - np.mean(l_deltas):+.4f}")

    # BTC skip-neg-delta filter
    btc_skip = np.array([not np.isnan(ds) and ds < 0 for ds in btc_delta_scores])
    btc_filtered = simulate_equity(trades, skip_mask=btc_skip,
                                    label="BTC skip-neg-delta")

    print(f"\n  BTC filter skips {sum(btc_skip)} of {n_trades} trades")
    # Show which trades are skipped
    skipped_cats = [trades[i]["category"] for i in range(n_trades) if btc_skip[i]]
    kept_cats = [trades[i]["category"] for i in range(n_trades) if not btc_skip[i]]
    print(f"  Skipped: {skipped_cats.count('W')}W, {skipped_cats.count('RL')}RL, {skipped_cats.count('SL')}SL")
    print(f"  Kept:    {kept_cats.count('W')}W, {kept_cats.count('RL')}RL, {kept_cats.count('SL')}SL")

    # ── Step 8: ETH-specific features ──
    print("\n" + "=" * 80)
    print("LAYERING ETH-SPECIFIC FEATURES ON TOP")
    print("=" * 80)

    print("\nStep 8: Computing ETH-specific technical features at entry...")
    eth_features = compute_eth_specific_features(eth_h_c, eth_h_v, eth_h_ts, trades)

    # Show feature discrimination
    for feat_name in ["price_roc_14", "bb_delta_14", "rsi_delta_14", "vol_ratio"]:
        w_vals = [eth_features[i][feat_name] for i in range(n_trades)
                  if trades[i]["category"] == "W" and not np.isnan(eth_features[i][feat_name])]
        l_vals = [eth_features[i][feat_name] for i in range(n_trades)
                  if trades[i]["category"] != "W" and not np.isnan(eth_features[i][feat_name])]
        if w_vals and l_vals:
            w_avg = np.mean(w_vals)
            l_avg = np.mean(l_vals)
            denom = max(abs(w_avg), abs(l_avg), 0.001)
            rel_gap = abs(w_avg - l_avg) / denom * 100
            direction = "W>L ✓" if w_avg > l_avg else "L>W ✓" if l_avg > w_avg else "≈"
            print(f"  {feat_name:>15}: W={w_avg:+.4f} L={l_avg:+.4f} gap={w_avg-l_avg:+.4f} "
                  f"rel={rel_gap:.0f}% {direction}")

    # ETH-specific filter: skip when ETH price_roc_14 < 0 AND bb_delta_14 < 0
    # (price falling AND BB contracting = weak momentum)
    eth_skip = np.array([
        not np.isnan(eth_features[i]["price_roc_14"]) and
        not np.isnan(eth_features[i]["bb_delta_14"]) and
        eth_features[i]["price_roc_14"] < 0 and
        eth_features[i]["bb_delta_14"] < 0
        for i in range(n_trades)
    ])
    eth_filtered = simulate_equity(trades, skip_mask=eth_skip,
                                    label="ETH features only")

    eth_skipped_cats = [trades[i]["category"] for i in range(n_trades) if eth_skip[i]]
    print(f"\n  ETH feature filter skips {sum(eth_skip)} trades")
    print(f"  Skipped: {eth_skipped_cats.count('W')}W, {eth_skipped_cats.count('RL')}RL, {eth_skipped_cats.count('SL')}SL")

    # Combined: BTC delta + ETH features
    combined_skip = btc_skip | eth_skip
    combined = simulate_equity(trades, skip_mask=combined_skip,
                                label="BTC delta + ETH features")

    comb_skipped_cats = [trades[i]["category"] for i in range(n_trades) if combined_skip[i]]
    print(f"\n  Combined filter skips {sum(combined_skip)} trades")
    print(f"  Skipped: {comb_skipped_cats.count('W')}W, {comb_skipped_cats.count('RL')}RL, {comb_skipped_cats.count('SL')}SL")

    # ── Step 9: Comparison table ──
    print("\n" + "=" * 80)
    print("COMPARISON TABLE")
    print("=" * 80)

    results = [baseline, btc_filtered, eth_filtered, combined]

    print(f"\n  {'Strategy':>30} | {'Return':>9} | {'MaxDD':>7} | {'Ret/DD':>7} | "
          f"{'Sharpe':>6} | {'WR':>5} | {'Trades':>6} | {'Skip':>4} | {'Final $':>10}")
    print(f"  {'-'*30}-+-{'-'*9}-+-{'-'*7}-+-{'-'*7}-+-{'-'*6}-+-{'-'*5}-+-{'-'*6}-+-{'-'*4}-+-{'-'*10}")
    for r in results:
        print(f"  {r['label']:>30} | {r['return_pct']:>+8,.0f}% | {r['max_dd']:>6.1f}% | "
              f"{r['ret_dd']:>6.1f}x | {r['sharpe']:>5.2f} | {r['win_rate']:>4.0f}% | "
              f"{r['n_trades']:>6} | {r['n_skipped']:>4} | ${r['final_equity']:>9,.0f}")

    # Delta vs baseline
    print(f"\n  DELTA vs ETH BASELINE ({baseline['return_pct']:+,.0f}%, "
          f"{baseline['max_dd']:.1f}% MaxDD, {baseline['ret_dd']:.1f}x Ret/DD)")
    print(f"  {'Strategy':>30} | {'Δ Return':>9} | {'Δ MaxDD':>8} | {'Δ Ret/DD':>8} | "
          f"{'Δ Sharpe':>8} | {'Worth it?':>9}")
    print(f"  {'-'*30}-+-{'-'*9}-+-{'-'*8}-+-{'-'*8}-+-{'-'*8}-+-{'-'*9}")
    for r in results[1:]:
        d_ret = r["return_pct"] - baseline["return_pct"]
        d_dd = r["max_dd"] - baseline["max_dd"]
        d_retdd = r["ret_dd"] - baseline["ret_dd"]
        d_sharpe = r["sharpe"] - baseline["sharpe"]
        worth = "YES" if (d_ret > 0 or (d_dd > 0 and d_retdd > 0)) else "NO"
        print(f"  {r['label']:>30} | {d_ret:>+8,.0f}pp | {d_dd:>+7.1f}pp | "
              f"{d_retdd:>+7.1f}x | {d_sharpe:>+7.2f} | {worth:>9}")

    # ── Step 10: Per-trade equity comparison ──
    print(f"\n  PER-TRADE EQUITY PROGRESSION")
    print(f"  {'#':>3} | {'Entry Date':>12} | {'Cat':>3} | {'Ret%':>7} | "
          f"{'Baseline':>12} | {'BTC filter':>12} | {'Combined':>12} |")
    print(f"  {'-'*3}-+-{'-'*12}-+-{'-'*3}-+-{'-'*7}-+-{'-'*12}-+-{'-'*12}-+-{'-'*12}-+")

    for i in range(n_trades):
        t = trades[i]
        b_eq = baseline["equity_curve"][i + 1]
        btc_eq = btc_filtered["equity_curve"][i + 1]
        comb_eq = combined["equity_curve"][i + 1]
        btc_label = f"${btc_eq:>10,.0f}" if not btc_skip[i] else "   (skip)  "
        comb_label = f"${comb_eq:>10,.0f}" if not combined_skip[i] else "   (skip)  "
        print(f"  {i+1:3d} | {t['entry_date']:>12} | {t['category']:>3} | "
              f"{t['return_pct']:>+6.1f}% | ${b_eq:>10,.0f} | {btc_label} | {comb_label} |")

    print(f"  {'':>3}   {'FINAL':>12}   {'':>3}   {'':>7}   "
          f"${baseline['final_equity']:>10,.0f}   ${btc_filtered['final_equity']:>10,.0f}   "
          f"${combined['final_equity']:>10,.0f}")

    # ── Step 11: Verdict ──
    print("\n" + "=" * 80)
    print("VERDICT")
    print("=" * 80)

    # Check if BTC filter works out-of-sample on ETH
    btc_improvement = btc_filtered["return_pct"] > baseline["return_pct"]
    btc_risk_improvement = btc_filtered["ret_dd"] > baseline["ret_dd"]

    if btc_improvement:
        print(f"\n  ✓ BTC skip-neg-delta IMPROVES ETH returns: "
              f"{baseline['return_pct']:+,.0f}% → {btc_filtered['return_pct']:+,.0f}% "
              f"(+{btc_filtered['return_pct'] - baseline['return_pct']:,.0f}pp)")
        print("    This is a legitimate out-of-sample validation — the filter was")
        print("    designed on BTC trade data and applied blind to ETH.")
    else:
        print(f"\n  ✗ BTC skip-neg-delta DOES NOT improve ETH returns: "
              f"{baseline['return_pct']:+,.0f}% → {btc_filtered['return_pct']:+,.0f}% "
              f"({btc_filtered['return_pct'] - baseline['return_pct']:+,.0f}pp)")
        if btc_risk_improvement:
            print(f"    However, risk-adjusted improves: Ret/DD {baseline['ret_dd']:.1f}x → "
                  f"{btc_filtered['ret_dd']:.1f}x")

    if combined["return_pct"] > btc_filtered["return_pct"]:
        print(f"\n  ✓ Adding ETH features further improves: "
              f"{btc_filtered['return_pct']:+,.0f}% → {combined['return_pct']:+,.0f}%")
    else:
        print(f"\n  ✗ ETH features don't add value on top of BTC filter: "
              f"{btc_filtered['return_pct']:+,.0f}% → {combined['return_pct']:+,.0f}%")

    # Caution about sample size
    print(f"\n  ⚠ CAUTION: {n_trades} trades is a small sample. "
          f"Skipping {sum(combined_skip)} leaves only {n_trades - sum(combined_skip)} trades.")
    print("    Results are suggestive but not statistically robust.")
    print("    The BTC filter was designed on BTC data — ETH is genuine out-of-sample,")
    print("    but both assets are highly correlated (BTC leads crypto market).")
    print("    The ETH-specific features were computed in-sample on this ETH data.")

    await conn.close()


if __name__ == "__main__":
    asyncio.run(main())

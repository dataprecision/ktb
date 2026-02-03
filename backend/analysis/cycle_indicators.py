#!/usr/bin/env python3
"""
Cycle-Top Indicator Analysis — BTC Backtest

Computes 8 free market-cycle-top indicators on historical BTC daily candles
and analyzes their values at every known trade entry point (45 trades, 2019-2025).

Determines if any indicator could have filtered losing trades without killing winners.

Dependencies: ccxt, numpy (both already installed)
No DB, no TA-Lib, pure numpy + ccxt.

Usage:
    python backend/analysis/cycle_indicators.py
"""

import time
import math
from datetime import datetime, timezone

import ccxt
import numpy as np


# ─────────────────────────────────────────────────────────────
# Known trade entries from strategy-research.md (Layer 7)
# ─────────────────────────────────────────────────────────────

WINNERS = [
    (2, "2019-03-29", 4095),
    (3, "2019-06-22", 8241),
    (8, "2020-07-27", 9513),
    (10, "2020-10-21", 10929),
    (12, "2020-12-16", 19764),
    (13, "2021-02-08", 35438),
    (14, "2021-03-29", 50782),
    (19, "2021-10-01", 48213),
    (24, "2023-03-14", 24774),
    (26, "2023-06-21", 28273),
    (28, "2023-11-09", 35484),
    (31, "2024-02-12", 44420),
    (34, "2024-05-15", 65299),
    (36, "2024-10-14", 64867),
    (37, "2024-11-06", 74484),
    (42, "2025-06-09", 108410),
]

REMAINING_LOSERS = [
    (1, "2019-03-05", 4012),
    (5, "2019-08-06", 10946),
    (6, "2020-02-14", 9882),
    (7, "2020-06-02", 9631),
    (27, "2023-07-13", 31436),
    (29, "2023-12-11", 43638),
    (39, "2025-01-13", 100552),
    (40, "2025-05-13", 106880),
    (41, "2025-06-02", 107762),
    (43, "2025-08-11", 118358),
    (44, "2025-09-08", 115636),
]

# Stopped-out losers — approximate dates from candle data context
# These were capped at -5% by the stop loss
STOPPED_LOSERS = [
    (4, "2019-07-10", 12559),
    (9, "2020-09-02", 11635),
    (11, "2020-11-25", 19115),
    (15, "2021-04-14", 63523),
    (16, "2021-05-10", 56229),
    (17, "2021-05-19", 43395),
    (18, "2021-09-07", 52661),
    (20, "2021-11-10", 66925),
    (21, "2021-12-27", 50662),
    (22, "2022-03-29", 47118),
    (23, "2022-11-10", 17035),
    (25, "2023-04-14", 30478),
    (30, "2024-01-02", 45218),
    (32, "2024-03-14", 73104),
    (33, "2024-04-08", 69399),
    (35, "2024-07-29", 66782),
    (38, "2024-12-18", 101309),
    (45, "2025-09-22", 113450),
]


# ─────────────────────────────────────────────────────────────
# Data fetching
# ─────────────────────────────────────────────────────────────

def fetch_btc_daily_candles():
    """Fetch BTC/USDT daily candles from Binance via CCXT (public, no API key)."""
    print("Fetching BTC/USDT daily candles from Binance...")
    exchange = ccxt.binance({"enableRateLimit": True})

    symbol = "BTC/USDT"
    timeframe = "1d"
    since = exchange.parse8601("2017-08-17T00:00:00Z")
    limit = 1000  # Binance max per request

    all_candles = []
    while True:
        candles = exchange.fetch_ohlcv(symbol, timeframe, since=since, limit=limit)
        if not candles:
            break
        all_candles.extend(candles)
        print(f"  fetched {len(all_candles)} candles through {datetime.utcfromtimestamp(candles[-1][0]/1000).strftime('%Y-%m-%d')}")
        since = candles[-1][0] + 86400000  # next day
        if len(candles) < limit:
            break
        time.sleep(0.2)

    print(f"Total: {len(all_candles)} daily candles\n")
    return all_candles


def candles_to_arrays(candles):
    """Convert CCXT candle list to numpy arrays."""
    arr = np.array(candles, dtype=np.float64)
    return {
        "timestamp": arr[:, 0],
        "open": arr[:, 1],
        "high": arr[:, 2],
        "low": arr[:, 3],
        "close": arr[:, 4],
        "volume": arr[:, 5],
    }


# ─────────────────────────────────────────────────────────────
# Indicator computation — pure numpy
# ─────────────────────────────────────────────────────────────

def sma(data, period):
    """Simple Moving Average."""
    out = np.full_like(data, np.nan)
    if len(data) < period:
        return out
    cumsum = np.cumsum(data)
    cumsum[period:] = cumsum[period:] - cumsum[:-period]
    out[period - 1:] = cumsum[period - 1:] / period
    return out


def rsi(close, period=14):
    """Relative Strength Index — Wilder's smoothing."""
    out = np.full_like(close, np.nan)
    delta = np.diff(close)
    gains = np.where(delta > 0, delta, 0.0)
    losses = np.where(delta < 0, -delta, 0.0)

    if len(gains) < period:
        return out

    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])

    rsi_vals = np.full(len(close), np.nan)
    if avg_loss == 0:
        rsi_vals[period] = 100.0
    else:
        rs = avg_gain / avg_loss
        rsi_vals[period] = 100.0 - (100.0 / (1.0 + rs))

    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_loss == 0:
            rsi_vals[i + 1] = 100.0
        else:
            rs = avg_gain / avg_loss
            rsi_vals[i + 1] = 100.0 - (100.0 / (1.0 + rs))

    return rsi_vals


def compute_log_regression(timestamps, closes):
    """
    Compute log regression on ln(price) vs days-since-genesis.
    Returns (slope, intercept) for the regression line on log prices.
    """
    # Days since BTC genesis (Jan 3 2009)
    genesis_ms = 1230940800000  # 2009-01-03 UTC in ms
    days = (timestamps - genesis_ms) / (86400.0 * 1000.0)

    log_prices = np.log(closes)

    # Only use valid data
    valid = ~np.isnan(log_prices) & (closes > 0) & (days > 0)
    if np.sum(valid) < 10:
        return None, None

    x = np.log(days[valid])
    y = log_prices[valid]

    # Linear regression on log(days) vs log(price)
    n = len(x)
    sum_x = np.sum(x)
    sum_y = np.sum(y)
    sum_xy = np.sum(x * y)
    sum_x2 = np.sum(x * x)
    denom = n * sum_x2 - sum_x * sum_x
    if denom == 0:
        return None, None

    slope = (n * sum_xy - sum_x * sum_y) / denom
    intercept = (sum_y - slope * sum_x) / n
    return slope, intercept


# ─────────────────────────────────────────────────────────────
# 8 Indicators
# ─────────────────────────────────────────────────────────────

def compute_all_indicators(data):
    """Compute all 8 cycle-top indicators. Returns dict of arrays aligned to daily candles."""
    close = data["close"]
    timestamps = data["timestamp"]
    n = len(close)

    indicators = {}

    # 1. Pi Cycle Top: 111d SMA crosses above 350d SMA × 2
    sma111 = sma(close, 111)
    sma350 = sma(close, 350)
    sma350x2 = sma350 * 2.0
    # Signal: how close 111d SMA is to crossing 350d SMA × 2
    # Ratio > 1 means cross has happened (bearish signal)
    pi_ratio = np.full(n, np.nan)
    valid = ~np.isnan(sma111) & ~np.isnan(sma350x2) & (sma350x2 > 0)
    pi_ratio[valid] = sma111[valid] / sma350x2[valid]
    indicators["pi_cycle_ratio"] = pi_ratio

    # Pi cross boolean (1 = crossed, potential top)
    pi_cross = np.zeros(n)
    for i in range(1, n):
        if not np.isnan(pi_ratio[i]) and not np.isnan(pi_ratio[i - 1]):
            if pi_ratio[i - 1] < 1.0 and pi_ratio[i] >= 1.0:
                pi_cross[i] = 1.0
    indicators["pi_cycle_cross"] = pi_cross

    # 2. Mayer Multiple: Price / 200d SMA
    sma200 = sma(close, 200)
    mayer = np.full(n, np.nan)
    valid = ~np.isnan(sma200) & (sma200 > 0)
    mayer[valid] = close[valid] / sma200[valid]
    indicators["mayer_multiple"] = mayer

    # 3. 2-Year MA Multiplier: Price / 730d SMA (top when > 5)
    sma730 = sma(close, 730)
    two_yr_mult = np.full(n, np.nan)
    valid = ~np.isnan(sma730) & (sma730 > 0)
    two_yr_mult[valid] = close[valid] / sma730[valid]
    indicators["two_year_ma_mult"] = two_yr_mult

    # 4. 4-Year MA Multiple: Price / 1460d SMA
    sma1460 = sma(close, 1460)
    four_yr_mult = np.full(n, np.nan)
    valid = ~np.isnan(sma1460) & (sma1460 > 0)
    four_yr_mult[valid] = close[valid] / sma1460[valid]
    indicators["four_year_ma_mult"] = four_yr_mult

    # 5. RSI 22-Day
    rsi22 = rsi(close, 22)
    indicators["rsi_22"] = rsi22

    # 6. Rainbow Chart: Log regression band position (1=cold, 5=hot)
    slope, intercept = compute_log_regression(timestamps, close)
    rainbow = np.full(n, np.nan)
    if slope is not None:
        genesis_ms = 1230940800000
        days = (timestamps - genesis_ms) / (86400.0 * 1000.0)
        # Regression line (fair value)
        log_days = np.log(np.maximum(days, 1.0))
        fair_log = intercept + slope * log_days
        fair_price = np.exp(fair_log)

        # Band multipliers: 9 bands from ~0.5x (fire sale) to ~5x+ (bubble)
        # Bands: 0.5, 0.7, 0.9, 1.1, 1.4, 1.8, 2.3, 3.0, 4.0
        # Position = which band price sits in, normalized 1-5
        band_mults = np.array([0.5, 0.7, 0.9, 1.1, 1.4, 1.8, 2.3, 3.0, 4.0])
        for i in range(n):
            if days[i] > 0 and close[i] > 0 and fair_price[i] > 0:
                ratio = close[i] / fair_price[i]
                # Map ratio to 1-5 scale
                band_pos = np.searchsorted(band_mults, ratio)
                rainbow[i] = 1.0 + (band_pos / len(band_mults)) * 4.0

    indicators["rainbow_band"] = rainbow

    # 7. 3-Month Annualized Ratio: (price / price_90d_ago)^(365/90) - 1
    ann_ratio = np.full(n, np.nan)
    for i in range(90, n):
        if close[i - 90] > 0:
            ratio_90d = close[i] / close[i - 90]
            if ratio_90d > 0:
                ann_ratio[i] = ratio_90d ** (365.0 / 90.0) - 1.0
    indicators["ann_ratio_3m"] = ann_ratio

    # 8. Golden Ratio Multiplier: 350d SMA × fibonacci levels
    # Fib levels: 1.6, 2, 3, 5, 8, 13, 21
    fib_levels = np.array([1.6, 2.0, 3.0, 5.0, 8.0, 13.0, 21.0])
    golden_band = np.full(n, np.nan)
    for i in range(n):
        if not np.isnan(sma350[i]) and sma350[i] > 0:
            price = close[i]
            band = 0
            for fl in fib_levels:
                if price > sma350[i] * fl:
                    band += 1
                else:
                    break
            golden_band[i] = band  # 0 = below 1.6x, 7 = above 21x
    indicators["golden_ratio_band"] = golden_band

    return indicators


# ─────────────────────────────────────────────────────────────
# Trade matching
# ─────────────────────────────────────────────────────────────

def find_candle_index(timestamps, date_str):
    """Find the daily candle index closest to a given date string (YYYY-MM-DD)."""
    target_dt = datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    target_ms = target_dt.timestamp() * 1000.0

    # Find closest candle
    diffs = np.abs(timestamps - target_ms)
    idx = np.argmin(diffs)

    # Allow up to 2 days tolerance (weekends, data gaps)
    diff_days = diffs[idx] / (86400.0 * 1000.0)
    if diff_days > 2.0:
        return None
    return int(idx)


def get_indicator_values_at_trades(data, indicators, trades):
    """Get all indicator values at each trade entry date."""
    results = []
    timestamps = data["timestamp"]

    for trade_num, date_str, entry_price in trades:
        idx = find_candle_index(timestamps, date_str)
        if idx is None:
            print(f"  WARNING: Could not find candle for trade #{trade_num} ({date_str})")
            continue

        actual_date = datetime.utcfromtimestamp(timestamps[idx] / 1000).strftime("%Y-%m-%d")
        actual_close = data["close"][idx]

        row = {
            "trade_num": trade_num,
            "date": date_str,
            "matched_date": actual_date,
            "entry_price": entry_price,
            "candle_close": actual_close,
        }
        for name, arr in indicators.items():
            row[name] = arr[idx] if idx < len(arr) else np.nan

        results.append(row)

    return results


# ─────────────────────────────────────────────────────────────
# Analysis & output
# ─────────────────────────────────────────────────────────────

INDICATOR_INFO = {
    "pi_cycle_ratio": {
        "name": "Pi Cycle Top (111/350×2 ratio)",
        "top_signal": "> 1.0",
        "thresholds": [0.90, 0.95, 1.00],
        "direction": "high_is_hot",
    },
    "mayer_multiple": {
        "name": "Mayer Multiple (Price / 200d SMA)",
        "top_signal": "> 2.4",
        "thresholds": [1.0, 1.2, 1.5, 2.0, 2.4],
        "direction": "high_is_hot",
    },
    "two_year_ma_mult": {
        "name": "2-Year MA Multiplier (Price / 730d SMA)",
        "top_signal": "> 5.0",
        "thresholds": [1.5, 2.0, 3.0, 4.0, 5.0],
        "direction": "high_is_hot",
    },
    "four_year_ma_mult": {
        "name": "4-Year MA Multiple (Price / 1460d SMA)",
        "top_signal": "> 3.5",
        "thresholds": [1.5, 2.0, 2.5, 3.0, 3.5],
        "direction": "high_is_hot",
    },
    "rsi_22": {
        "name": "RSI 22-Day",
        "top_signal": "> 80",
        "thresholds": [60, 65, 70, 75, 80],
        "direction": "high_is_hot",
    },
    "rainbow_band": {
        "name": "Rainbow Chart (1=cold, 5=hot)",
        "top_signal": "> 4.0",
        "thresholds": [2.0, 2.5, 3.0, 3.5, 4.0],
        "direction": "high_is_hot",
    },
    "ann_ratio_3m": {
        "name": "3-Month Annualized Ratio",
        "top_signal": "> 5.0 (500%)",
        "thresholds": [1.0, 2.0, 3.0, 5.0, 10.0],
        "direction": "high_is_hot",
    },
    "golden_ratio_band": {
        "name": "Golden Ratio Multiplier (350d SMA × fib, 0-7)",
        "top_signal": "> 4",
        "thresholds": [1, 2, 3, 4, 5],
        "direction": "high_is_hot",
    },
}


def analyze_indicator(indicator_key, winner_vals, loser_vals, stopped_vals):
    """Analyze one indicator's discriminating power."""
    info = INDICATOR_INFO[indicator_key]

    # Filter NaN values
    w_vals = [v for v in winner_vals if not np.isnan(v)]
    l_vals = [v for v in loser_vals if not np.isnan(v)]
    s_vals = [v for v in stopped_vals if not np.isnan(v)]
    all_loser_vals = l_vals + s_vals

    if not w_vals or not all_loser_vals:
        return None

    w_avg = np.mean(w_vals)
    w_med = np.median(w_vals)
    l_avg = np.mean(all_loser_vals)
    l_med = np.median(all_loser_vals)
    rl_avg = np.mean(l_vals) if l_vals else float("nan")
    sl_avg = np.mean(s_vals) if s_vals else float("nan")
    gap = w_avg - l_avg

    lines = []
    lines.append(f"\n{'='*70}")
    lines.append(f"  {info['name']}")
    lines.append(f"  Top signal: {info['top_signal']}")
    lines.append(f"{'='*70}")
    lines.append(f"  Winners avg at entry:           {w_avg:8.3f}  (median {w_med:.3f}, n={len(w_vals)})")
    lines.append(f"  Remaining losers avg at entry:   {rl_avg:8.3f}  (n={len(l_vals)})")
    lines.append(f"  Stopped losers avg at entry:     {sl_avg:8.3f}  (n={len(s_vals)})")
    lines.append(f"  ALL losers avg at entry:         {l_avg:8.3f}  (median {l_med:.3f}, n={len(all_loser_vals)})")
    lines.append(f"  Gap (winners - losers):          {gap:+8.3f}  {'SIGNAL' if abs(gap) > 0.1 * max(abs(w_avg), 0.01) else '(weak/no signal)'}")
    lines.append("")

    # Threshold analysis
    lines.append("  Threshold analysis (blocking entries above threshold):")
    lines.append(f"  {'Threshold':>12}  {'Winners blocked':>16}  {'Losers blocked':>16}  {'Verdict':>10}")
    lines.append(f"  {'-'*12}  {'-'*16}  {'-'*16}  {'-'*10}")

    for thresh in info["thresholds"]:
        if info["direction"] == "high_is_hot":
            w_blocked = sum(1 for v in w_vals if v > thresh)
            l_blocked = sum(1 for v in all_loser_vals if v > thresh)
        else:
            w_blocked = sum(1 for v in w_vals if v < thresh)
            l_blocked = sum(1 for v in all_loser_vals if v < thresh)

        w_pct = w_blocked / len(w_vals) * 100 if w_vals else 0
        l_pct = l_blocked / len(all_loser_vals) * 100 if all_loser_vals else 0

        # Verdict: good if blocks more losers than winners proportionally
        if l_blocked == 0 and w_blocked == 0:
            verdict = "NO EFFECT"
        elif w_blocked == 0 and l_blocked > 0:
            verdict = "GOOD"
        elif l_pct > w_pct * 2:
            verdict = "OK"
        elif l_pct > w_pct:
            verdict = "MARGINAL"
        else:
            verdict = "BAD"

        lines.append(
            f"  > {thresh:>8.2f}  "
            f"{w_blocked:>3}/{len(w_vals)} ({w_pct:5.1f}%)  "
            f"{l_blocked:>3}/{len(all_loser_vals)} ({l_pct:5.1f}%)  "
            f"{verdict:>10}"
        )

    return "\n".join(lines)


def print_full_trade_table(winner_results, loser_results, stopped_results, indicator_keys):
    """Print full table with all trades and all indicator values."""
    all_trades = []
    for r in winner_results:
        r["category"] = "WINNER"
        all_trades.append(r)
    for r in loser_results:
        r["category"] = "REMAINING LOSER"
        all_trades.append(r)
    for r in stopped_results:
        r["category"] = "STOPPED LOSER"
        all_trades.append(r)

    all_trades.sort(key=lambda x: x["trade_num"])

    # Column widths
    short_keys = {
        "pi_cycle_ratio": "PiCyc",
        "mayer_multiple": "Mayer",
        "two_year_ma_mult": "2YrMA",
        "four_year_ma_mult": "4YrMA",
        "rsi_22": "RSI22",
        "rainbow_band": "Rainb",
        "ann_ratio_3m": "Ann3M",
        "golden_ratio_band": "GoldR",
    }

    # Header
    print(f"\n{'='*140}")
    print("FULL TRADE TABLE — All 45 Trades with 8 Cycle-Top Indicators at Entry")
    print(f"{'='*140}")

    header = f"{'#':>3} {'Date':>10} {'Entry$':>8} {'Close$':>8} {'Category':>15}"
    for key in indicator_keys:
        header += f" {short_keys.get(key, key[:5]):>7}"
    print(header)
    print("-" * len(header))

    for t in all_trades:
        line = f"{t['trade_num']:>3} {t['date']:>10} {t['entry_price']:>8,.0f} {t['candle_close']:>8,.0f} {t['category']:>15}"
        for key in indicator_keys:
            val = t.get(key, np.nan)
            if np.isnan(val):
                line += f" {'N/A':>7}"
            elif key == "rsi_22":
                line += f" {val:>7.1f}"
            elif key == "golden_ratio_band":
                line += f" {val:>7.0f}"
            elif key == "ann_ratio_3m":
                line += f" {val:>7.1f}"
            else:
                line += f" {val:>7.3f}"
        print(line)


def verify_pi_cycle_tops(data, indicators):
    """Verify Pi Cycle historically crossed at known BTC tops."""
    pi_cross = indicators["pi_cycle_cross"]
    timestamps = data["timestamp"]

    known_tops = [
        ("2013-11-29", "Nov 2013 top"),
        ("2017-12-17", "Dec 2017 top"),
        ("2021-04-14", "Apr 2021 top"),
    ]

    print("\n" + "=" * 70)
    print("VERIFICATION: Pi Cycle Cross at Known BTC Tops")
    print("=" * 70)

    # Find all Pi crosses
    cross_indices = np.where(pi_cross == 1.0)[0]
    if len(cross_indices) > 0:
        print(f"\nAll Pi Cycle crosses found in data ({len(cross_indices)} total):")
        for idx in cross_indices:
            dt = datetime.utcfromtimestamp(timestamps[idx] / 1000).strftime("%Y-%m-%d")
            price = data["close"][idx]
            print(f"  {dt}  BTC = ${price:,.0f}")
    else:
        print("\n  No Pi Cycle crosses detected in the data range.")
        print("  Note: Binance data starts Aug 2017, so 2013 top cannot be verified.")

    for target_date, label in known_tops:
        idx = find_candle_index(timestamps, target_date)
        if idx is not None:
            ratio = indicators["pi_cycle_ratio"][idx]
            close_val = data["close"][idx]
            if not np.isnan(ratio):
                status = "CROSSED" if ratio >= 1.0 else f"ratio = {ratio:.4f}"
                print(f"\n  {label} ({target_date}): BTC = ${close_val:,.0f}, Pi ratio = {ratio:.4f} [{status}]")

                # Check window around the top
                window = 30
                start = max(0, idx - window)
                end = min(len(pi_cross), idx + window)
                nearby_crosses = np.where(pi_cross[start:end] == 1.0)[0]
                if len(nearby_crosses) > 0:
                    for c in nearby_crosses:
                        c_idx = start + c
                        c_date = datetime.utcfromtimestamp(timestamps[c_idx] / 1000).strftime("%Y-%m-%d")
                        print(f"    Cross within ±{window}d window: {c_date}")
                else:
                    print(f"    No cross within ±{window}d window")
            else:
                print(f"\n  {label}: insufficient data (need 350d warmup)")
        else:
            print(f"\n  {label}: date not in dataset (Binance starts Aug 2017)")


def print_current_values(data, indicators):
    """Print most recent indicator values for verification."""
    n = len(data["close"])
    last_idx = n - 1
    last_date = datetime.utcfromtimestamp(data["timestamp"][last_idx] / 1000).strftime("%Y-%m-%d")
    last_close = data["close"][last_idx]

    print(f"\n{'='*70}")
    print(f"CURRENT VALUES (as of {last_date}, BTC = ${last_close:,.0f})")
    print(f"{'='*70}")

    for key, info in INDICATOR_INFO.items():
        val = indicators[key][last_idx]
        if np.isnan(val):
            print(f"  {info['name']:>45}: N/A (insufficient warmup)")
        elif key == "ann_ratio_3m":
            print(f"  {info['name']:>45}: {val:>8.2f} ({val*100:.0f}%)")
        else:
            print(f"  {info['name']:>45}: {val:>8.3f}")

    print("\nCross-check these values against CoinMarketCap/LookIntoBitcoin")


# ─────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────

def main():
    # 1. Fetch data
    candles = fetch_btc_daily_candles()
    data = candles_to_arrays(candles)

    print(f"Data range: {datetime.utcfromtimestamp(data['timestamp'][0]/1000).strftime('%Y-%m-%d')}"
          f" to {datetime.utcfromtimestamp(data['timestamp'][-1]/1000).strftime('%Y-%m-%d')}")
    print(f"Total candles: {len(data['close'])}")

    # 2. Compute all 8 indicators
    print("\nComputing indicators...")
    indicators = compute_all_indicators(data)

    indicator_keys = list(INDICATOR_INFO.keys())

    # Print current values for verification
    print_current_values(data, indicators)

    # Verify Pi Cycle at known tops
    verify_pi_cycle_tops(data, indicators)

    # 3. Get indicator values at trade entries
    print("\n\nMatching trades to candles...")
    winner_results = get_indicator_values_at_trades(data, indicators, WINNERS)
    loser_results = get_indicator_values_at_trades(data, indicators, REMAINING_LOSERS)
    stopped_results = get_indicator_values_at_trades(data, indicators, STOPPED_LOSERS)

    print(f"  Matched: {len(winner_results)} winners, {len(loser_results)} remaining losers, {len(stopped_results)} stopped losers")

    # 4. Full trade table
    print_full_trade_table(winner_results, loser_results, stopped_results, indicator_keys)

    # 5. Indicator-by-indicator analysis
    print(f"\n\n{'#'*70}")
    print("INDICATOR ANALYSIS — Discriminating Power")
    print(f"{'#'*70}")

    for key in indicator_keys:
        w_vals = [r[key] for r in winner_results]
        l_vals = [r[key] for r in loser_results]
        s_vals = [r[key] for r in stopped_results]

        analysis = analyze_indicator(key, w_vals, l_vals, s_vals)
        if analysis:
            print(analysis)

    # 6. Summary
    print(f"\n\n{'='*70}")
    print("SUMMARY — Which indicators could filter losing trades?")
    print(f"{'='*70}")

    print("""
The goal: find thresholds that block losers WITHOUT killing winners.

For a threshold to be useful, it must:
  1. Block a meaningful fraction of losers (>30%)
  2. Block few or no winners (<10%)
  3. The gap between winner/loser averages must be significant

This analysis covers the same 45 BTC trades from the strategy backtest:
  - 16 Winners (avg +28.4%, avg hold 31d)
  - 11 Remaining Losers (avg -2.55%, survived 5% stop)
  - 18 Stopped Losers (capped at -5% by stop loss)

Key finding from the strategy research: technical indicators look IDENTICAL
at entries that become winners vs losers. The market looks strong right
before it reverses. This analysis tests whether CYCLE-LEVEL indicators
(which measure position in the multi-year BTC cycle) fare any better than
the 30 intra-cycle technical indicators already tested.
""")

    # Quick summary table
    print(f"\n{'Indicator':>40} | {'W avg':>7} | {'L avg':>7} | {'Gap':>7} | Signal?")
    print(f"{'-'*40}-+-{'-'*7}-+-{'-'*7}-+-{'-'*7}-+-{'-'*10}")

    for key in indicator_keys:
        w_vals = [r[key] for r in winner_results if not np.isnan(r[key])]
        l_vals = [r[key] for r in loser_results if not np.isnan(r[key])]
        s_vals = [r[key] for r in stopped_results if not np.isnan(r[key])]
        all_l = l_vals + s_vals

        if not w_vals or not all_l:
            continue

        w_avg = np.mean(w_vals)
        l_avg = np.mean(all_l)
        gap = w_avg - l_avg
        signal = "YES" if abs(gap) > 0.1 * max(abs(w_avg), 0.01) else "no"

        name = INDICATOR_INFO[key]["name"]
        if len(name) > 40:
            name = name[:37] + "..."
        print(f"{name:>40} | {w_avg:>7.3f} | {l_avg:>7.3f} | {gap:>+7.3f} | {signal}")


if __name__ == "__main__":
    main()

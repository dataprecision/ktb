#!/usr/bin/env python3
"""
On-Chain Cycle-Top Indicator Analysis — BTC Backtest

Computes 8 on-chain / third-party cycle-top indicators using FREE APIs:
  - CoinMetrics Community API (no key needed)
  - Blockchain.info API (no key needed)
  - BTC issuance schedule (computed)

These are fundamentally different from price-derived indicators because they
measure blockchain activity, holder behavior, and miner economics — things
invisible to price charts.

Dependencies: ccxt, numpy, urllib (stdlib)
"""

import time
import json
import math
import urllib.request
from datetime import datetime, timezone, timedelta

import ccxt
import numpy as np


# ─────────────────────────────────────────────────────────────
# Known trade entries (same as cycle_indicators.py)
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

def fetch_coinmetrics(metrics, start="2017-01-01", end="2026-02-03"):
    """Fetch daily metrics from CoinMetrics Community API (free, no key)."""
    metric_str = ",".join(metrics)
    url = (
        f"https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
        f"?assets=btc&metrics={metric_str}"
        f"&start_time={start}&end_time={end}"
        f"&frequency=1d&page_size=10000"
    )
    print(f"Fetching CoinMetrics: {metric_str}...")

    all_rows = []
    while url:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
        rows = data.get("data", [])
        all_rows.extend(rows)
        url = data.get("next_page_url", "")
        if url:
            time.sleep(0.5)

    print(f"  Got {len(all_rows)} daily rows")
    return all_rows


def fetch_blockchain_info(chart_name, start_date="2017-01-01"):
    """Fetch chart data from blockchain.info API (free, no key)."""
    # Calculate timespan in days from start_date to now
    start = datetime.strptime(start_date, "%Y-%m-%d")
    days = (datetime.now() - start).days + 30
    timespan = f"{days}days"

    url = f"https://api.blockchain.info/charts/{chart_name}?timespan={timespan}&format=json&sampled=false"
    print(f"Fetching blockchain.info: {chart_name}...")

    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode())

    values = data.get("values", [])
    print(f"  Got {len(values)} data points")
    return values


def fetch_btc_daily_candles():
    """Fetch BTC/USDT daily candles from Binance."""
    print("Fetching BTC/USDT daily candles from Binance...")
    exchange = ccxt.binance({"enableRateLimit": True})
    symbol = "BTC/USDT"
    since = exchange.parse8601("2017-08-17T00:00:00Z")
    limit = 1000

    all_candles = []
    while True:
        candles = exchange.fetch_ohlcv(symbol, "1d", since=since, limit=limit)
        if not candles:
            break
        all_candles.extend(candles)
        since = candles[-1][0] + 86400000
        if len(candles) < limit:
            break
        time.sleep(0.2)

    print(f"  Got {len(all_candles)} daily candles")
    return all_candles


# ─────────────────────────────────────────────────────────────
# Helper: build date-indexed lookup
# ─────────────────────────────────────────────────────────────

def build_date_index(rows, key_field="time"):
    """Build {YYYY-MM-DD: row} dict from API rows."""
    index = {}
    for row in rows:
        if key_field == "time":
            date_str = row["time"][:10]
        elif key_field == "x":
            date_str = datetime.utcfromtimestamp(row["x"]).strftime("%Y-%m-%d")
        else:
            continue
        index[date_str] = row
    return index


def sma(data, period):
    """Simple Moving Average over array."""
    out = np.full_like(data, np.nan)
    if len(data) < period:
        return out
    cumsum = np.cumsum(data)
    cumsum[period:] = cumsum[period:] - cumsum[:-period]
    out[period - 1:] = cumsum[period - 1:] / period
    return out


# ─────────────────────────────────────────────────────────────
# Compute 8 on-chain indicators
# ─────────────────────────────────────────────────────────────

def compute_onchain_indicators(cm_data, miner_rev_data, candles):
    """
    Compute 8 on-chain cycle indicators.

    Returns: (dates[], indicators{name: values[]})
    All arrays aligned to the CoinMetrics date index.
    """
    # Build date-indexed lookups
    cm_index = build_date_index(cm_data, "time")
    miner_index = build_date_index(miner_rev_data, "x")

    # Build candle date index for price data
    candle_index = {}
    for c in candles:
        dt = datetime.utcfromtimestamp(c[0] / 1000).strftime("%Y-%m-%d")
        candle_index[dt] = {"close": c[4]}

    # Get sorted dates
    dates = sorted(cm_index.keys())
    n = len(dates)

    # Extract arrays
    mvrv = np.full(n, np.nan)
    mkt_cap = np.full(n, np.nan)
    issuance_usd = np.full(n, np.nan)
    supply = np.full(n, np.nan)
    exchange_inflow = np.full(n, np.nan)
    exchange_outflow = np.full(n, np.nan)
    active_addresses = np.full(n, np.nan)
    miner_revenue = np.full(n, np.nan)
    price = np.full(n, np.nan)

    for i, d in enumerate(dates):
        row = cm_index[d]
        if row.get("CapMVRVCur"):
            mvrv[i] = float(row["CapMVRVCur"])
        if row.get("CapMrktCurUSD"):
            mkt_cap[i] = float(row["CapMrktCurUSD"])
        if row.get("IssTotUSD"):
            issuance_usd[i] = float(row["IssTotUSD"])
        if row.get("SplyCur"):
            supply[i] = float(row["SplyCur"])
        if row.get("FlowInExUSD"):
            val = row["FlowInExUSD"]
            if isinstance(val, str) and val:
                exchange_inflow[i] = float(val)
            elif isinstance(val, (int, float)):
                exchange_inflow[i] = float(val)
        if row.get("FlowOutExUSD"):
            val = row["FlowOutExUSD"]
            if isinstance(val, str) and val:
                exchange_outflow[i] = float(val)
            elif isinstance(val, (int, float)):
                exchange_outflow[i] = float(val)
        if row.get("AdrActCnt"):
            active_addresses[i] = float(row["AdrActCnt"])

        mr = miner_index.get(d)
        if mr:
            miner_revenue[i] = float(mr["y"])

        cp = candle_index.get(d)
        if cp:
            price[i] = cp["close"]

    indicators = {}

    # ──────────────────────────────────────────────
    # 1. MVRV Z-Score
    #    (Market Cap - Realized Cap) / std(Market Cap)
    #    CoinMetrics gives us the raw MVRV ratio directly
    #    Z-Score variant: we compute rolling z-score of MVRV
    # ──────────────────────────────────────────────
    indicators["mvrv_ratio"] = mvrv.copy()

    # MVRV Z-Score: use rolling mean and std over 365 days
    mvrv_mean = sma(mvrv, 365)
    mvrv_std = np.full(n, np.nan)
    for i in range(364, n):
        window = mvrv[i - 364:i + 1]
        valid = window[~np.isnan(window)]
        if len(valid) > 10:
            mvrv_std[i] = np.std(valid)
    mvrv_z = np.full(n, np.nan)
    valid = ~np.isnan(mvrv) & ~np.isnan(mvrv_mean) & ~np.isnan(mvrv_std) & (mvrv_std > 0)
    mvrv_z[valid] = (mvrv[valid] - mvrv_mean[valid]) / mvrv_std[valid]
    indicators["mvrv_zscore"] = mvrv_z

    # ──────────────────────────────────────────────
    # 2. NUPL (Net Unrealized Profit/Loss)
    #    = (Market Cap - Realized Cap) / Market Cap
    #    = 1 - (1 / MVRV)
    # ──────────────────────────────────────────────
    nupl = np.full(n, np.nan)
    valid = ~np.isnan(mvrv) & (mvrv > 0)
    nupl[valid] = 1.0 - (1.0 / mvrv[valid])
    indicators["nupl"] = nupl

    # ──────────────────────────────────────────────
    # 3. Puell Multiple
    #    = Daily miner revenue / 365d MA of miner revenue
    # ──────────────────────────────────────────────
    miner_rev_365ma = sma(miner_revenue, 365)
    puell = np.full(n, np.nan)
    valid = ~np.isnan(miner_revenue) & ~np.isnan(miner_rev_365ma) & (miner_rev_365ma > 0)
    puell[valid] = miner_revenue[valid] / miner_rev_365ma[valid]
    indicators["puell_multiple"] = puell

    # ──────────────────────────────────────────────
    # 4. Stock-to-Flow (S2F)
    #    Stock = current supply
    #    Flow = annual issuance (daily issuance × 365)
    #    S2F = Stock / Flow
    #    S2F Multiple = Price / S2F-model-predicted-price
    # ──────────────────────────────────────────────
    # Use 30-day avg issuance to smooth halving transitions
    iss_30d = sma(issuance_usd, 30)
    s2f_ratio = np.full(n, np.nan)
    for i in range(n):
        if not np.isnan(supply[i]) and not np.isnan(iss_30d[i]) and iss_30d[i] > 0:
            daily_iss_btc = iss_30d[i] / max(price[i], 1) if not np.isnan(price[i]) and price[i] > 0 else np.nan
            if not np.isnan(daily_iss_btc) and daily_iss_btc > 0:
                annual_flow = daily_iss_btc * 365
                s2f_ratio[i] = supply[i] / annual_flow

    # S2F model price (PlanB's original): price = exp(-1.84) * S2F^3.36
    # S2F multiple = actual price / model price
    s2f_multiple = np.full(n, np.nan)
    for i in range(n):
        if not np.isnan(s2f_ratio[i]) and s2f_ratio[i] > 0 and not np.isnan(price[i]):
            model_price = math.exp(-1.84) * (s2f_ratio[i] ** 3.36)
            if model_price > 0:
                s2f_multiple[i] = price[i] / model_price
    indicators["s2f_ratio"] = s2f_ratio
    indicators["s2f_multiple"] = s2f_multiple

    # ──────────────────────────────────────────────
    # 5. Exchange Net Flow (30d rolling)
    #    Net flow = inflow - outflow (positive = selling pressure)
    #    Normalize by market cap for comparability
    # ──────────────────────────────────────────────
    net_flow = np.full(n, np.nan)
    valid = ~np.isnan(exchange_inflow) & ~np.isnan(exchange_outflow)
    net_flow[valid] = exchange_inflow[valid] - exchange_outflow[valid]
    net_flow_30d = sma(net_flow, 30)
    # Normalize by market cap
    exchange_flow_ratio = np.full(n, np.nan)
    valid = ~np.isnan(net_flow_30d) & ~np.isnan(mkt_cap) & (mkt_cap > 0)
    exchange_flow_ratio[valid] = net_flow_30d[valid] / mkt_cap[valid] * 100  # as percentage
    indicators["exchange_netflow_pct"] = exchange_flow_ratio

    # ──────────────────────────────────────────────
    # 6. Active Address Momentum (30d vs 365d)
    #    Rising addresses = growing network = bullish
    #    Ratio > 1 = accelerating adoption
    # ──────────────────────────────────────────────
    addr_30d = sma(active_addresses, 30)
    addr_365d = sma(active_addresses, 365)
    addr_momentum = np.full(n, np.nan)
    valid = ~np.isnan(addr_30d) & ~np.isnan(addr_365d) & (addr_365d > 0)
    addr_momentum[valid] = addr_30d[valid] / addr_365d[valid]
    indicators["addr_momentum"] = addr_momentum

    # ──────────────────────────────────────────────
    # 7. Thermocap Multiple
    #    = Market Cap / Cumulative Miner Revenue
    #    Measures how much market values BTC relative to
    #    total security spend (all-time miner earnings)
    # ──────────────────────────────────────────────
    # Use CoinMetrics issuance as proxy for miner revenue
    cum_issuance = np.nancumsum(np.where(np.isnan(issuance_usd), 0, issuance_usd))
    # Also accumulate blockchain.info miner revenue where available
    cum_miner_rev = np.nancumsum(np.where(np.isnan(miner_revenue), 0, miner_revenue))
    # Use the better source (miner_revenue includes fees)
    thermocap = np.full(n, np.nan)
    for i in range(n):
        cum_rev = cum_miner_rev[i] if cum_miner_rev[i] > 0 else cum_issuance[i]
        if not np.isnan(mkt_cap[i]) and cum_rev > 0:
            thermocap[i] = mkt_cap[i] / cum_rev
    indicators["thermocap_multiple"] = thermocap

    # ──────────────────────────────────────────────
    # 8. Supply on Exchanges (% of total)
    #    Declining exchange supply = HODLing = bullish
    #    High exchange supply = selling pressure
    # ──────────────────────────────────────────────
    exchange_supply_pct = np.full(n, np.nan)
    # CoinMetrics gives SplyExNtv (supply on exchanges in BTC)
    # We already have it in the raw data
    for i, d in enumerate(dates):
        row = cm_index[d]
        if row.get("SplyExNtv") and not np.isnan(supply[i]):
            val = row["SplyExNtv"]
            if isinstance(val, str) and val:
                ex_sply = float(val)
            elif isinstance(val, (int, float)):
                ex_sply = float(val)
            else:
                continue
            if supply[i] > 0:
                exchange_supply_pct[i] = (ex_sply / supply[i]) * 100
    indicators["exchange_supply_pct"] = exchange_supply_pct

    return dates, indicators


# ─────────────────────────────────────────────────────────────
# Trade matching and analysis
# ─────────────────────────────────────────────────────────────

def find_date_index(dates, target_date):
    """Find index of target_date in dates list. Returns closest within 3 days."""
    target = datetime.strptime(target_date, "%Y-%m-%d")
    best_idx = None
    best_diff = timedelta(days=999)

    for i, d in enumerate(dates):
        dt = datetime.strptime(d, "%Y-%m-%d")
        diff = abs(dt - target)
        if diff < best_diff:
            best_diff = diff
            best_idx = i

    if best_diff > timedelta(days=3):
        return None
    return best_idx


def get_values_at_trades(dates, indicators, trades):
    """Get all indicator values at each trade entry."""
    results = []
    for trade_num, date_str, entry_price in trades:
        idx = find_date_index(dates, date_str)
        if idx is None:
            print(f"  WARNING: No data for trade #{trade_num} ({date_str})")
            continue

        row = {
            "trade_num": trade_num,
            "date": date_str,
            "matched_date": dates[idx],
            "entry_price": entry_price,
        }
        for name, arr in indicators.items():
            row[name] = arr[idx] if idx < len(arr) else np.nan
        results.append(row)

    return results


INDICATOR_INFO = {
    "mvrv_ratio": {
        "name": "MVRV Ratio (Market/Realized Value)",
        "top_signal": "> 3.5 (historically tops at 3.5-8)",
        "thresholds": [1.5, 2.0, 2.5, 3.0, 3.5],
        "direction": "high_is_hot",
        "description": "Compares market cap to realized cap (cost basis of all coins). High = overvalued.",
    },
    "mvrv_zscore": {
        "name": "MVRV Z-Score (rolling 1yr)",
        "top_signal": "> 2.0 (historically tops at 7+)",
        "thresholds": [0.0, 0.5, 1.0, 1.5, 2.0],
        "direction": "high_is_hot",
        "description": "Standardized MVRV. Extreme positive = bubble territory.",
    },
    "nupl": {
        "name": "NUPL (Net Unrealized Profit/Loss)",
        "top_signal": "> 0.75 (euphoria zone)",
        "thresholds": [0.25, 0.40, 0.50, 0.60, 0.75],
        "direction": "high_is_hot",
        "description": "Fraction of market cap that is unrealized profit. >0.75 = euphoria.",
    },
    "puell_multiple": {
        "name": "Puell Multiple (Miner Revenue / 365d MA)",
        "top_signal": "> 4.0 (historically tops)",
        "thresholds": [1.0, 1.5, 2.0, 3.0, 4.0],
        "direction": "high_is_hot",
        "description": "Miner profitability relative to norm. High = miners selling, price overextended.",
    },
    "s2f_multiple": {
        "name": "S2F Multiple (Price / S2F Model Price)",
        "top_signal": "> 3.0 (above model)",
        "thresholds": [0.5, 1.0, 1.5, 2.0, 3.0],
        "direction": "high_is_hot",
        "description": "Price relative to Stock-to-Flow model. >1 = above model prediction.",
    },
    "exchange_netflow_pct": {
        "name": "Exchange Net Flow (30d avg, % of mcap)",
        "top_signal": "> 0 (net inflows = selling pressure)",
        "thresholds": [-0.02, -0.01, 0.0, 0.01, 0.02],
        "direction": "high_is_hot",
        "description": "Net BTC flowing into exchanges. Positive = deposits for selling.",
    },
    "thermocap_multiple": {
        "name": "Thermocap Multiple (Mcap / Cum. Miner Rev)",
        "top_signal": "> 32 (historically extreme)",
        "thresholds": [8, 16, 24, 32, 48],
        "direction": "high_is_hot",
        "description": "Market valuation per dollar of cumulative security spend.",
    },
    "exchange_supply_pct": {
        "name": "Exchange Supply (% of total BTC)",
        "top_signal": "Rising = distribution, Falling = accumulation",
        "thresholds": [5.0, 6.0, 7.0, 8.0, 10.0],
        "direction": "high_is_hot",
        "description": "BTC held on exchanges. Declining = bullish (HODLing), Rising = bearish.",
    },
}


def analyze_indicator(key, winner_vals, loser_vals, stopped_vals):
    """Analyze discriminating power of one indicator."""
    info = INDICATOR_INFO[key]

    w = [v for v in winner_vals if not np.isnan(v)]
    l = [v for v in loser_vals if not np.isnan(v)]
    s = [v for v in stopped_vals if not np.isnan(v)]
    all_l = l + s

    if not w or not all_l:
        return f"\n  {info['name']}: INSUFFICIENT DATA\n"

    w_avg = np.mean(w)
    w_med = np.median(w)
    l_avg = np.mean(all_l)
    l_med = np.median(all_l)
    rl_avg = np.mean(l) if l else float("nan")
    sl_avg = np.mean(s) if s else float("nan")
    gap = w_avg - l_avg
    rel_gap = abs(gap) / max(abs(w_avg), 0.001)

    lines = []
    lines.append(f"\n{'='*72}")
    lines.append(f"  {info['name']}")
    lines.append(f"  {info['description']}")
    lines.append(f"  Top signal: {info['top_signal']}")
    lines.append(f"{'='*72}")
    lines.append(f"  Winners avg:           {w_avg:>10.4f}  (median {w_med:.4f}, n={len(w)})")
    lines.append(f"  Remaining losers avg:  {rl_avg:>10.4f}  (n={len(l)})")
    lines.append(f"  Stopped losers avg:    {sl_avg:>10.4f}  (n={len(s)})")
    lines.append(f"  ALL losers avg:        {l_avg:>10.4f}  (median {l_med:.4f}, n={len(all_l)})")
    lines.append(f"  Gap (W - L):           {gap:>+10.4f}  ({rel_gap*100:.1f}% relative)")

    # Direction assessment
    if info["direction"] == "high_is_hot":
        if gap > 0 and rel_gap > 0.1:
            lines.append(f"  Assessment: Winners enter at HIGHER {key} — WRONG direction for filter")
        elif gap < 0 and rel_gap > 0.1:
            lines.append(f"  Assessment: Winners enter at LOWER {key} — CORRECT direction!")
        else:
            lines.append(f"  Assessment: No meaningful gap — non-discriminating")

    lines.append("")
    lines.append("  Threshold analysis (block entries above threshold):")
    lines.append(f"  {'Thresh':>10}  {'W block':>12}  {'L block':>12}  {'Ratio':>8}  Verdict")
    lines.append(f"  {'-'*10}  {'-'*12}  {'-'*12}  {'-'*8}  -------")

    for thresh in info["thresholds"]:
        if info["direction"] == "high_is_hot":
            wb = sum(1 for v in w if v > thresh)
            lb = sum(1 for v in all_l if v > thresh)
        else:
            wb = sum(1 for v in w if v < thresh)
            lb = sum(1 for v in all_l if v < thresh)

        wp = wb / len(w) * 100
        lp = lb / len(all_l) * 100

        if lb == 0 and wb == 0:
            verdict = "NO EFFECT"
        elif wb == 0 and lb > 0:
            verdict = "GOOD"
        elif lp > wp * 2 and lb > 2:
            verdict = "OK"
        elif lp > wp:
            verdict = "MARGINAL"
        else:
            verdict = "BAD"

        lines.append(
            f"  > {thresh:>7.3f}  "
            f"{wb:>3}/{len(w):>2} ({wp:5.1f}%)  "
            f"{lb:>3}/{len(all_l):>2} ({lp:5.1f}%)  "
            f"{lp/(wp+0.01):.1f}:1     "
            f"{verdict}"
        )

    return "\n".join(lines)


def print_full_table(dates, indicators, w_res, l_res, s_res):
    """Print full trade table with all on-chain indicators."""
    all_trades = []
    for r in w_res:
        r["cat"] = "WIN"
        all_trades.append(r)
    for r in l_res:
        r["cat"] = "R.LOSS"
        all_trades.append(r)
    for r in s_res:
        r["cat"] = "S.LOSS"
        all_trades.append(r)

    all_trades.sort(key=lambda x: x["trade_num"])

    short = {
        "mvrv_ratio": "MVRV",
        "mvrv_zscore": "MVRVz",
        "nupl": "NUPL",
        "puell_multiple": "Puell",
        "s2f_multiple": "S2Fx",
        "exchange_netflow_pct": "ExNet%",
        "thermocap_multiple": "Therm",
        "exchange_supply_pct": "ExSp%",
    }

    keys = list(INDICATOR_INFO.keys())

    print(f"\n{'='*150}")
    print("FULL TRADE TABLE — 45 Trades with 8 On-Chain Indicators at Entry")
    print(f"{'='*150}")

    hdr = f"{'#':>3} {'Date':>10} {'Entry$':>8} {'Cat':>6}"
    for k in keys:
        hdr += f" {short.get(k, k[:5]):>7}"
    print(hdr)
    print("-" * len(hdr))

    for t in all_trades:
        line = f"{t['trade_num']:>3} {t['date']:>10} {t['entry_price']:>8,} {t['cat']:>6}"
        for k in keys:
            v = t.get(k, np.nan)
            if np.isnan(v):
                line += f" {'N/A':>7}"
            elif k == "thermocap_multiple":
                line += f" {v:>7.1f}"
            elif k in ("exchange_supply_pct", "exchange_netflow_pct"):
                line += f" {v:>7.3f}"
            else:
                line += f" {v:>7.3f}"
        print(line)


# ─────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────

def main():
    print("=" * 72)
    print("ON-CHAIN CYCLE-TOP INDICATOR ANALYSIS — BTC BACKTEST")
    print("=" * 72)
    print()

    # 1. Fetch data from 3 sources
    cm_metrics = [
        "CapMVRVCur", "CapMrktCurUSD", "IssTotUSD", "IssTotNtv",
        "SplyCur", "FlowInExUSD", "FlowOutExUSD", "AdrActCnt", "SplyExNtv"
    ]
    cm_data = fetch_coinmetrics(cm_metrics)
    miner_data = fetch_blockchain_info("miners-revenue")
    candles = fetch_btc_daily_candles()
    print()

    # 2. Compute indicators
    print("Computing on-chain indicators...")
    dates, indicators = compute_onchain_indicators(cm_data, miner_data, candles)
    print(f"Date range: {dates[0]} to {dates[-1]} ({len(dates)} days)")

    # 3. Print current values
    last_idx = len(dates) - 1
    print(f"\n{'='*72}")
    print(f"CURRENT VALUES (as of {dates[last_idx]})")
    print(f"{'='*72}")
    for key, info in INDICATOR_INFO.items():
        val = indicators[key][last_idx]
        if np.isnan(val):
            print(f"  {info['name']:>50}: N/A")
        else:
            print(f"  {info['name']:>50}: {val:>10.4f}")

    # 4. Match trades
    print("\nMatching trades to on-chain data...")
    w_res = get_values_at_trades(dates, indicators, WINNERS)
    l_res = get_values_at_trades(dates, indicators, REMAINING_LOSERS)
    s_res = get_values_at_trades(dates, indicators, STOPPED_LOSERS)
    print(f"  Matched: {len(w_res)}W, {len(l_res)}RL, {len(s_res)}SL")

    # 5. Full table
    print_full_table(dates, indicators, w_res, l_res, s_res)

    # 6. Indicator analysis
    print(f"\n\n{'#'*72}")
    print("ON-CHAIN INDICATOR ANALYSIS — Discriminating Power")
    print(f"{'#'*72}")

    indicator_keys = list(INDICATOR_INFO.keys())
    for key in indicator_keys:
        w_vals = [r[key] for r in w_res]
        l_vals = [r[key] for r in l_res]
        s_vals = [r[key] for r in s_res]
        print(analyze_indicator(key, w_vals, l_vals, s_vals))

    # 7. Summary
    print(f"\n\n{'='*72}")
    print("SUMMARY — On-Chain Indicators vs Price-Derived")
    print(f"{'='*72}")
    print()
    print(f"{'Indicator':>50} | {'W avg':>8} | {'L avg':>8} | {'Gap':>8} | Signal?")
    print(f"{'-'*50}-+-{'-'*8}-+-{'-'*8}-+-{'-'*8}-+-{'-'*10}")

    for key in indicator_keys:
        w_vals = [r[key] for r in w_res if not np.isnan(r[key])]
        l_vals = [r[key] for r in l_res if not np.isnan(r[key])]
        s_vals = [r[key] for r in s_res if not np.isnan(r[key])]
        all_l = l_vals + s_vals

        if not w_vals or not all_l:
            continue

        w_avg = np.mean(w_vals)
        l_avg = np.mean(all_l)
        gap = w_avg - l_avg
        rel_gap = abs(gap) / max(abs(w_avg), 0.001)
        signal = "YES" if rel_gap > 0.10 else "no"

        name = INDICATOR_INFO[key]["name"]
        if len(name) > 50:
            name = name[:47] + "..."
        print(f"{name:>50} | {w_avg:>8.4f} | {l_avg:>8.4f} | {gap:>+8.4f} | {signal}")

    print("""
KEY QUESTION: Do on-chain indicators measure something DIFFERENT
from price, the way Fear & Greed measures sentiment?

On-chain indicators measure:
  - Holder cost basis (MVRV, NUPL) → who is in profit/loss
  - Miner economics (Puell, Thermocap) → production cost vs price
  - Exchange behavior (Net Flow, Supply %) → selling vs holding
  - Network activity (Active Addresses) → adoption/usage
  - Scarcity model (S2F) → supply-side valuation

These are FUNDAMENTALLY DIFFERENT from price-derived oscillators
(RSI, MACD, BB) because they capture on-chain behavior that is
invisible to price charts.

If any indicator shows winners entering at significantly LOWER values
than losers, it could serve as a "don't enter when overheated" filter.
""")


if __name__ == "__main__":
    main()

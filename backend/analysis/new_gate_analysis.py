#!/usr/bin/env python3
"""
New Gate Analysis — BTC & ETH with Cycle Indicator Gates

Compares old ema_spread gate vs new cycle indicator gates found by sweep:
  BTC: rainbow_band < p40  (train 18.1x, test 10.3x Ret/DD)
  ETH: thermocap_multiple < p70  (train 13.2x, test 8.6x)
       rainbow_band < p80  (train 10.9x, test 8.6x)

For each asset:
  1. Old gate (BTC ema_spread 90d > -0.002)
  2. New gate (cycle indicator)
  3. New gate + skip-neg-delta
  4. Full comparison table with Sharpe, DD, Return, per-trade equity

Usage:
    cd backend && python -m analysis.new_gate_analysis
"""

import asyncio
import os
from datetime import datetime, timedelta, timezone

import asyncpg
import numpy as np

# ─────────────────────────────────────────────────────────────
# Config
# ─────────────────────────────────────────────────────────────

BTC_STOP_PCT = 4.0
ETH_STOP_PCT = 7.0
TIME_EXIT_BARS = 10
TIME_EXIT_MIN_RET = 1.0
BB_ENTRY_THRESHOLD = 0.85
FEE_PCT = 0.1
INITIAL_EQUITY = 1200.0
YEARS = 8.0  # for CAGR

INDICATOR_COLS = [
    "pi_cycle_ratio", "mayer_multiple", "two_year_ma_mult", "four_year_ma_mult",
    "rsi_22", "rainbow_band", "ann_ratio_3m", "golden_ratio_band",
    "mvrv_ratio", "mvrv_zscore", "nupl", "puell_multiple",
    "s2f_multiple", "exchange_netflow_pct", "thermocap_multiple", "exchange_supply_pct",
    "active_addr_mom", "addr_bal_growth", "hash_ribbon", "fee_multiple",
    "tx_momentum", "roi_1yr", "roi_30d", "vol_momentum", "nvm_ratio",
]


# ─────────────────────────────────────────────────────────────
# DB + Loading
# ─────────────────────────────────────────────────────────────

async def get_db():
    url = os.environ.get("KTB_DB_URL", "postgresql://localhost:5432/ktb")
    url = url.replace("postgresql+asyncpg://", "postgresql://")
    return await asyncpg.connect(url)


async def load_5m(conn, symbol, start, end):
    rows = await conn.fetch(
        """SELECT timestamp, open, high, low, close, volume
           FROM candles WHERE symbol=$1 AND timeframe='5m'
           AND timestamp >= $2 AND timestamp <= $3 ORDER BY timestamp""",
        symbol, start, end)
    if not rows:
        return None
    ts = [r["timestamp"] for r in rows]
    o = np.array([float(r["open"]) for r in rows])
    h = np.array([float(r["high"]) for r in rows])
    l = np.array([float(r["low"]) for r in rows])
    c = np.array([float(r["close"]) for r in rows])
    v = np.array([float(r["volume"]) for r in rows])
    print(f"    {symbol}: {len(rows):,} candles ({ts[0].date()} to {ts[-1].date()})")
    return ts, o, h, l, c, v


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

def resample_daily(timestamps, opens, highs, lows, closes, volumes):
    day_map = {}
    for i, ts in enumerate(timestamps):
        k = ts.strftime("%Y-%m-%d")
        if k not in day_map:
            day_map[k] = []
        day_map[k].append(i)
    days = sorted(day_map.keys())
    n = len(days)
    d_ts, d_o, d_h, d_l, d_c, d_v = [], np.empty(n), np.empty(n), np.empty(n), np.empty(n), np.empty(n)
    for di, d in enumerate(days):
        ix = day_map[d]
        d_ts.append(datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=timezone.utc))
        d_o[di], d_h[di], d_l[di], d_c[di], d_v[di] = opens[ix[0]], np.max(highs[ix]), np.min(lows[ix]), closes[ix[-1]], np.sum(volumes[ix])
    return d_ts, d_o, d_h, d_l, d_c, d_v


def resample_12h(timestamps, opens, highs, lows, closes, volumes):
    pm = {}
    for i, ts in enumerate(timestamps):
        k = (ts.strftime("%Y-%m-%d"), 0 if ts.hour < 12 else 1)
        if k not in pm:
            pm[k] = []
        pm[k].append(i)
    keys = sorted(pm.keys())
    n = len(keys)
    h_ts, h_o, h_h, h_l, h_c, h_v = [], np.empty(n), np.empty(n), np.empty(n), np.empty(n), np.empty(n)
    for hi, k in enumerate(keys):
        ix = pm[k]
        h_ts.append(datetime.strptime(k[0], "%Y-%m-%d").replace(hour=0 if k[1] == 0 else 12, tzinfo=timezone.utc))
        h_o[hi], h_h[hi], h_l[hi], h_c[hi], h_v[hi] = opens[ix[0]], np.max(highs[ix]), np.min(lows[ix]), closes[ix[-1]], np.sum(volumes[ix])
    return h_ts, h_o, h_h, h_l, h_c, h_v


# ─────────────────────────────────────────────────────────────
# Indicators
# ─────────────────────────────────────────────────────────────

def ema_arr(c, p):
    r = np.full_like(c, np.nan)
    if len(c) < p:
        return r
    a = 2.0 / (p + 1)
    r[p - 1] = np.mean(c[:p])
    for i in range(p, len(c)):
        r[i] = c[i] * a + r[i - 1] * (1 - a)
    return r


def sma_arr(c, p):
    r = np.full_like(c, np.nan)
    for i in range(p - 1, len(c)):
        r[i] = np.mean(c[i - p + 1:i + 1])
    return r


def rolling_std(c, p):
    r = np.full_like(c, np.nan)
    for i in range(p - 1, len(c)):
        r[i] = np.std(c[i - p + 1:i + 1], ddof=0)
    return r


def bb_position_arr(c, p=20, ns=2.0):
    mid = sma_arr(c, p)
    s = rolling_std(c, p)
    u, l = mid + ns * s, mid - ns * s
    w = u - l
    return np.where(w > 0, (c - l) / w, np.nan)


def rolling_mean(a, w):
    r = np.full_like(a, np.nan)
    for i in range(w - 1, len(a)):
        v = a[i - w + 1:i + 1]
        ok = ~np.isnan(v)
        if np.sum(ok) >= w // 2:
            r[i] = np.nanmean(v)
    return r


# ─────────────────────────────────────────────────────────────
# Gate Builders
# ─────────────────────────────────────────────────────────────

def make_ema_spread_gate(daily_c, daily_ts, threshold=-0.002, window=90):
    """Old gate: ema_spread rolling avg > threshold."""
    e9, e21 = ema_arr(daily_c, 9), ema_arr(daily_c, 21)
    spread = (e9 - e21) / np.where(e21 != 0, e21, np.nan)
    sm = rolling_mean(spread, window)
    gate = {}
    for i, ts in enumerate(daily_ts):
        k = ts.strftime("%Y-%m-%d")
        gate[k] = bool(not np.isnan(sm[i]) and sm[i] > threshold)
    return gate


def make_cycle_gate(ind_dates, ind_matrix, col_name, pctile_threshold, direction="below"):
    """New gate: cycle indicator expanding percentile vs threshold."""
    j = INDICATOR_COLS.index(col_name)
    col = ind_matrix[:, j]
    n = len(col)
    pctiles = np.full(n, np.nan)
    for i in range(30, n):
        past = col[:i + 1]
        valid = past[~np.isnan(past)]
        if len(valid) >= 20:
            val = col[i]
            if not np.isnan(val):
                pctiles[i] = np.sum(valid <= val) / len(valid) * 100.0
    gate = {}
    for i, d in enumerate(ind_dates):
        k = d.strftime("%Y-%m-%d") if hasattr(d, 'strftime') else str(d)
        if not np.isnan(pctiles[i]):
            gate[k] = (pctiles[i] < pctile_threshold) if direction == "below" else (pctiles[i] > pctile_threshold)
        else:
            gate[k] = False
    return gate


def make_always_on(daily_ts):
    return {ts.strftime("%Y-%m-%d"): True for ts in daily_ts}


# ─────────────────────────────────────────────────────────────
# Trade Generator
# ─────────────────────────────────────────────────────────────

def generate_trades(h_ts, h_o, h_h, h_l, h_c, d_ts, d_c, gate, stop_pct):
    n = len(h_ts)
    e9h, e21h = ema_arr(h_c, 9), ema_arr(h_c, 21)
    bb = bb_position_arr(h_c, 20, 2.0)
    e9d, e21d = ema_arr(d_c, 9), ema_arr(d_c, 21)

    # Map daily to 12h
    dmap = {ts.strftime("%Y-%m-%d"): i for i, ts in enumerate(d_ts)}
    de9 = np.full(n, np.nan)
    de21 = np.full(n, np.nan)
    for i, ts in enumerate(h_ts):
        k = ts.strftime("%Y-%m-%d")
        if k in dmap:
            di = dmap[k]
            de9[i], de21[i] = e9d[di], e21d[di]
        elif i > 0:
            de9[i], de21[i] = de9[i - 1], de21[i - 1]

    trades = []
    in_trade = False
    ep, ei, ets, pp, bars = 0.0, 0, None, 0.0, 0

    for i in range(1, n):
        if any(np.isnan(x) for x in [e9h[i], e21h[i], bb[i], de9[i], de21[i]]):
            continue

        if in_trade:
            pp = max(pp, h_h[i])
            bars += 1
            cr = (h_c[i] - ep) / ep * 100.0
            mae = (min(h_l[ei:i + 1]) - ep) / ep * 100.0
            pr = (pp - ep) / ep * 100.0
            sp = ep * (1 - stop_pct / 100.0)

            if h_l[i] <= sp:
                trades.append(_t(ets, ep, sp, -stop_pct - 2 * FEE_PCT, pr, min(mae, -stop_pct),
                    (h_ts[i] - ets).total_seconds() / 3600, "stop", "SL"))
                in_trade = False
                continue
            if bars >= TIME_EXIT_BARS and cr < TIME_EXIT_MIN_RET:
                cat = "W" if cr - 2 * FEE_PCT > 0 else "RL"
                trades.append(_t(ets, ep, h_c[i], cr - 2 * FEE_PCT, pr, mae,
                    (h_ts[i] - ets).total_seconds() / 3600, "time", cat))
                in_trade = False
                continue
            if de9[i] < de21[i] or e9h[i] < e21h[i]:
                cat = "W" if cr - 2 * FEE_PCT > 0 else "RL"
                trades.append(_t(ets, ep, h_c[i], cr - 2 * FEE_PCT, pr, mae,
                    (h_ts[i] - ets).total_seconds() / 3600, "ema_cross", cat))
                in_trade = False
                continue
        else:
            dk = h_ts[i].strftime("%Y-%m-%d")
            if not gate.get(dk, False):
                continue
            db = de9[i] > de21[i]
            hb = e9h[i] > e21h[i]
            bok = bb[i] > BB_ENTRY_THRESHOLD
            phb = e9h[i - 1] <= e21h[i - 1]
            hcross = phb and hb
            pdb = de9[i - 1] <= de21[i - 1]
            dcross = pdb and db

            if (hcross or dcross) and db and hb and bok:
                ep, ei, ets, pp, bars = h_c[i], i, h_ts[i], h_h[i], 0
                in_trade = True
    return trades


def _t(ets, ep, xp, rp, pp, mae, hh, xr, cat):
    return {"entry_date": ets.strftime("%Y-%m-%d"), "entry_price": ep, "exit_price": xp,
            "return_pct": rp, "peak_pct": pp, "mae_pct": mae, "hold_hours": hh,
            "exit_reason": xr, "category": cat}


# ─────────────────────────────────────────────────────────────
# Skip-Neg-Delta Filter
# ─────────────────────────────────────────────────────────────

def compute_delta_scores(trades, ind_dates, ind_matrix):
    """Compute mean 14d indicator delta at each trade entry."""
    n_days, n_ind = ind_matrix.shape
    date_map = {}
    for i, d in enumerate(ind_dates):
        k = d.strftime("%Y-%m-%d") if hasattr(d, 'strftime') else str(d)
        date_map[k] = i

    # 14d deltas for all indicators
    delta_14 = np.full((n_days, n_ind), np.nan)
    for j in range(n_ind):
        col = ind_matrix[:, j]
        for i in range(14, n_days):
            if not np.isnan(col[i]) and not np.isnan(col[i - 14]):
                delta_14[i, j] = col[i] - col[i - 14]

    scores = []
    for t in trades:
        ed = t["entry_date"]
        idx = date_map.get(ed)
        if idx is None:
            dt = datetime.strptime(ed, "%Y-%m-%d")
            for off in [1, -1, 2, -2]:
                alt = (dt + timedelta(days=off)).strftime("%Y-%m-%d")
                idx = date_map.get(alt)
                if idx is not None:
                    break
        if idx is not None and idx < n_days:
            row = delta_14[idx]
            valid = ~np.isnan(row)
            if np.sum(valid) > 5:
                scores.append(np.nanmean(row))
            else:
                scores.append(np.nan)
        else:
            scores.append(np.nan)
    return np.array(scores)


# ─────────────────────────────────────────────────────────────
# Equity Simulation
# ─────────────────────────────────────────────────────────────

def simulate(trades, skip=None, label=""):
    if not trades:
        return {"label": label, "return_pct": 0, "max_dd": 0, "ret_dd": 0,
                "sharpe": 0, "cagr": 0, "win_rate": 0, "n_trades": 0, "n_skip": 0,
                "final": INITIAL_EQUITY, "curve": [INITIAL_EQUITY]}
    eq = INITIAL_EQUITY
    pk = eq
    mdd = 0.0
    rets = []
    nw = 0
    curve = [eq]
    nt = 0
    ns = 0

    for i, t in enumerate(trades):
        if skip is not None and skip[i]:
            curve.append(eq)
            ns += 1
            continue
        r = t["return_pct"]
        eq += eq * r / 100.0
        curve.append(eq)
        rets.append(r)
        nt += 1
        if r > 0:
            nw += 1
        pk = max(pk, eq)
        dd = (eq - pk) / pk * 100.0
        if dd < mdd:
            mdd = dd

    tr = (eq - INITIAL_EQUITY) / INITIAL_EQUITY * 100.0
    rd = abs(tr / mdd) if mdd != 0 else 0.0
    wr = nw / nt * 100.0 if nt > 0 else 0.0
    cagr = ((eq / INITIAL_EQUITY) ** (1 / YEARS) - 1) * 100.0 if eq > 0 else 0.0
    ra = np.array(rets)
    sh = np.mean(ra) / np.std(ra) * np.sqrt(6) if len(ra) > 1 and np.std(ra) > 0 else 0.0

    return {"label": label, "return_pct": tr, "max_dd": mdd, "ret_dd": rd,
            "sharpe": sh, "cagr": cagr, "win_rate": wr, "n_trades": nt, "n_skip": ns,
            "final": eq, "curve": curve}


# ─────────────────────────────────────────────────────────────
# Print helpers
# ─────────────────────────────────────────────────────────────

def print_trades(trades, label):
    n = len(trades)
    nw = sum(1 for t in trades if t["category"] == "W")
    nrl = sum(1 for t in trades if t["category"] == "RL")
    nsl = sum(1 for t in trades if t["category"] == "SL")
    print(f"\n  {label}: {n} trades ({nw}W, {nrl}RL, {nsl}SL)")

    print(f"  {'#':>3} | {'Entry':>12} | {'$':>8} | {'Ret%':>7} | {'Peak%':>7} | "
          f"{'Hold':>6} | {'Exit':>10} | {'Cat':>3}")
    print(f"  {'-'*3}-+-{'-'*12}-+-{'-'*8}-+-{'-'*7}-+-{'-'*7}-+-{'-'*6}-+-{'-'*10}-+-{'-'*3}")
    for i, t in enumerate(trades):
        hd = t["hold_hours"] / 24
        print(f"  {i+1:3d} | {t['entry_date']:>12} | ${t['entry_price']:>7,.0f} | "
              f"{t['return_pct']:>+6.1f}% | {t['peak_pct']:>+6.1f}% | "
              f"{hd:>5.1f}d | {t['exit_reason']:>10} | {t['category']:>3}")

    if nw > 0:
        aw = np.mean([t["return_pct"] for t in trades if t["category"] == "W"])
        al = np.mean([t["return_pct"] for t in trades if t["category"] != "W"])
        print(f"  Avg W: {aw:+.1f}% | Avg L: {al:+.1f}% | WR: {nw/n*100:.0f}%")


def print_comparison(results, baseline_label):
    print(f"\n  {'Strategy':>35} | {'Return':>9} | {'CAGR':>6} | {'MaxDD':>7} | "
          f"{'Ret/DD':>7} | {'Sharpe':>6} | {'WR':>5} | {'#':>3} | {'Skip':>4} | {'Final $':>10}")
    print(f"  {'-'*35}-+-{'-'*9}-+-{'-'*6}-+-{'-'*7}-+-{'-'*7}-+-{'-'*6}-+-{'-'*5}-+-{'-'*3}-+-{'-'*4}-+-{'-'*10}")
    for r in results:
        print(f"  {r['label']:>35} | {r['return_pct']:>+8,.0f}% | {r['cagr']:>5.1f}% | "
              f"{r['max_dd']:>6.1f}% | {r['ret_dd']:>6.1f}x | {r['sharpe']:>5.2f} | "
              f"{r['win_rate']:>4.0f}% | {r['n_trades']:>3} | {r['n_skip']:>4} | ${r['final']:>9,.0f}")

    # Delta table
    base = next(r for r in results if r["label"] == baseline_label)
    print(f"\n  DELTA vs {baseline_label}")
    print(f"  {'Strategy':>35} | {'Δ Ret':>8} | {'Δ DD':>7} | {'Δ Ret/DD':>8} | {'Δ Sharpe':>8} | {'Better?':>7}")
    print(f"  {'-'*35}-+-{'-'*8}-+-{'-'*7}-+-{'-'*8}-+-{'-'*8}-+-{'-'*7}")
    for r in results:
        if r["label"] == baseline_label:
            continue
        dr = r["return_pct"] - base["return_pct"]
        dd = r["max_dd"] - base["max_dd"]
        drd = r["ret_dd"] - base["ret_dd"]
        ds = r["sharpe"] - base["sharpe"]
        better = "YES" if (r["ret_dd"] > base["ret_dd"] and r["return_pct"] > 0) else "NO"
        print(f"  {r['label']:>35} | {dr:>+7,.0f}pp | {dd:>+6.1f}pp | "
              f"{drd:>+7.1f}x | {ds:>+7.2f} | {better:>7}")


def print_equity_progression(trades, results_list, skip_masks):
    """Show per-trade equity for all strategies side by side."""
    n = len(trades)
    labels = [r["label"][:18] for r in results_list]
    header = f"  {'#':>3} | {'Entry':>12} | {'Cat':>3} | {'Ret%':>7}"
    for lb in labels:
        header += f" | {lb:>14}"
    print(header)
    print(f"  {'-'*3}-+-{'-'*12}-+-{'-'*3}-+-{'-'*7}" + "".join(f"-+-{'-'*14}" for _ in labels))

    for i in range(n):
        t = trades[i]
        row = f"  {i+1:3d} | {t['entry_date']:>12} | {t['category']:>3} | {t['return_pct']:>+6.1f}%"
        for ri, r in enumerate(results_list):
            eq = r["curve"][i + 1]
            sk = skip_masks[ri]
            if sk is not None and sk[i]:
                row += f" |    {'(skip)':>10}"
            else:
                row += f" | ${eq:>12,.0f}"
        print(row)


# ─────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────

async def main():
    print("=" * 110)
    print("NEW GATE ANALYSIS — BTC & ETH with Cycle Indicator Gates")
    print("=" * 110)
    print()
    print("  BTC new gate: rainbow_band < p40  (sweep winner: train 18.1x, test 10.3x)")
    print("  ETH new gate: thermocap_multiple < p70  (sweep winner: train 13.2x, test 8.6x)")
    print("  Also testing: rainbow_band < p80 for ETH (train 10.9x, test 8.6x)")
    print()

    conn = await get_db()
    start = datetime(2017, 8, 17, tzinfo=timezone.utc)
    end = datetime(2026, 2, 1, tzinfo=timezone.utc)

    print("Loading data...")
    btc_raw = await load_5m(conn, "BTC/USDT", start, end)
    eth_raw = await load_5m(conn, "ETH/USDT", start, end)
    ind_dates, ind_matrix = await load_cycle_indicators(conn)
    await conn.close()

    if not btc_raw or not eth_raw or ind_dates is None:
        print("ERROR: Missing data")
        return

    print(f"    Indicators: {len(ind_dates)} days × {ind_matrix.shape[1]} cols")

    print("\nResampling...")
    btc_d = resample_daily(*btc_raw)
    btc_h = resample_12h(*btc_raw)
    eth_d = resample_daily(*eth_raw)
    eth_h = resample_12h(*eth_raw)
    print(f"    BTC: {len(btc_d[0])} daily, {len(btc_h[0])} 12h")
    print(f"    ETH: {len(eth_d[0])} daily, {len(eth_h[0])} 12h")

    # ──────────────────────────────────────────
    # Build gates
    # ──────────────────────────────────────────
    print("\nBuilding gates...")

    # Old gate: BTC ema_spread 90d > -0.002
    old_gate = make_ema_spread_gate(btc_d[4], btc_d[0], -0.002, 90)
    on_old = sum(v for v in old_gate.values())
    print(f"  Old (BTC ema_spread 90d > -0.002): {on_old}/{len(old_gate)} days ON ({on_old/len(old_gate)*100:.0f}%)")

    # BTC new gate: rainbow_band < p40
    btc_new_gate = make_cycle_gate(ind_dates, ind_matrix, "rainbow_band", 40, "below")
    on_btc_new = sum(v for v in btc_new_gate.values())
    print(f"  BTC new (rainbow_band < p40):      {on_btc_new}/{len(btc_new_gate)} days ON ({on_btc_new/len(btc_new_gate)*100:.0f}%)")

    # ETH new gate: thermocap_multiple < p70
    eth_new_gate1 = make_cycle_gate(ind_dates, ind_matrix, "thermocap_multiple", 70, "below")
    on_eth1 = sum(v for v in eth_new_gate1.values())
    print(f"  ETH new1 (thermocap < p70):        {on_eth1}/{len(eth_new_gate1)} days ON ({on_eth1/len(eth_new_gate1)*100:.0f}%)")

    # ETH alt gate: rainbow_band < p80
    eth_new_gate2 = make_cycle_gate(ind_dates, ind_matrix, "rainbow_band", 80, "below")
    on_eth2 = sum(v for v in eth_new_gate2.values())
    print(f"  ETH new2 (rainbow_band < p80):     {on_eth2}/{len(eth_new_gate2)} days ON ({on_eth2/len(eth_new_gate2)*100:.0f}%)")

    no_gate = make_always_on(btc_d[0])

    # ══════════════════════════════════════════
    # BTC ANALYSIS
    # ══════════════════════════════════════════
    print("\n" + "=" * 110)
    print("BTC — OLD GATE vs NEW GATE vs NEW GATE + SKIP-NEG-DELTA")
    print("=" * 110)

    btc_trades_no_gate = generate_trades(*btc_h[:5], btc_d[0], btc_d[4], no_gate, BTC_STOP_PCT)
    btc_trades_old = generate_trades(*btc_h[:5], btc_d[0], btc_d[4], old_gate, BTC_STOP_PCT)
    btc_trades_new = generate_trades(*btc_h[:5], btc_d[0], btc_d[4], btc_new_gate, BTC_STOP_PCT)

    print_trades(btc_trades_no_gate, "BTC No Gate")
    print_trades(btc_trades_old, "BTC Old Gate (ema_spread)")
    print_trades(btc_trades_new, "BTC New Gate (rainbow_band < p40)")

    # Delta scores for new gate trades
    btc_deltas = compute_delta_scores(btc_trades_new, ind_dates, ind_matrix)
    btc_skip = np.array([not np.isnan(d) and d < 0 for d in btc_deltas])
    n_neg = sum(btc_skip)
    print(f"\n  Skip-neg-delta on new gate: {n_neg}/{len(btc_trades_new)} trades skipped")
    w_del = [btc_deltas[i] for i in range(len(btc_trades_new)) if btc_trades_new[i]["category"] == "W" and not np.isnan(btc_deltas[i])]
    l_del = [btc_deltas[i] for i in range(len(btc_trades_new)) if btc_trades_new[i]["category"] != "W" and not np.isnan(btc_deltas[i])]
    if w_del and l_del:
        print(f"  W avg delta: {np.mean(w_del):+.4f} | L avg delta: {np.mean(l_del):+.4f} | Gap: {np.mean(w_del)-np.mean(l_del):+.4f}")

    # Simulate
    btc_r_nogate = simulate(btc_trades_no_gate, label="No gate")
    btc_r_old = simulate(btc_trades_old, label="Old: ema_spread -0.002")
    btc_r_new = simulate(btc_trades_new, label="New: rainbow_band <p40")
    btc_r_new_filt = simulate(btc_trades_new, skip=btc_skip, label="New + skip-neg-delta")

    # Hold benchmark
    first_p = btc_h[4][0]  # first 12h close
    last_p = btc_h[4][-1]
    hold_ret = (last_p - first_p) / first_p * 100.0
    hold_eq = INITIAL_EQUITY * (1 + hold_ret / 100.0)
    btc_hold = {"label": "BUY & HOLD", "return_pct": hold_ret, "max_dd": -70.0,
                "ret_dd": abs(hold_ret / 70.0), "sharpe": 0, "cagr": ((hold_eq / INITIAL_EQUITY) ** (1/YEARS) - 1) * 100,
                "win_rate": 0, "n_trades": 0, "n_skip": 0, "final": hold_eq, "curve": []}

    btc_results = [btc_hold, btc_r_nogate, btc_r_old, btc_r_new, btc_r_new_filt]
    print_comparison(btc_results, "Old: ema_spread -0.002")

    # Per-trade equity for top configs
    print(f"\n  PER-TRADE EQUITY (BTC new gate trades)")
    no_skip = np.zeros(len(btc_trades_new), dtype=bool)
    print_equity_progression(btc_trades_new,
        [btc_r_new, btc_r_new_filt],
        [no_skip, btc_skip])

    # ══════════════════════════════════════════
    # ETH ANALYSIS
    # ══════════════════════════════════════════
    print("\n" + "=" * 110)
    print("ETH — OLD GATE vs NEW GATES vs NEW GATE + SKIP-NEG-DELTA")
    print("=" * 110)

    eth_trades_no_gate = generate_trades(*eth_h[:5], eth_d[0], eth_d[4], no_gate, ETH_STOP_PCT)
    eth_trades_old = generate_trades(*eth_h[:5], eth_d[0], eth_d[4], old_gate, ETH_STOP_PCT)
    eth_trades_new1 = generate_trades(*eth_h[:5], eth_d[0], eth_d[4], eth_new_gate1, ETH_STOP_PCT)
    eth_trades_new2 = generate_trades(*eth_h[:5], eth_d[0], eth_d[4], eth_new_gate2, ETH_STOP_PCT)

    print_trades(eth_trades_no_gate, "ETH No Gate")
    print_trades(eth_trades_old, "ETH Old Gate (BTC ema_spread)")
    print_trades(eth_trades_new1, "ETH New Gate 1 (thermocap < p70)")
    print_trades(eth_trades_new2, "ETH New Gate 2 (rainbow_band < p80)")

    # Delta scores for best new gate
    eth_deltas1 = compute_delta_scores(eth_trades_new1, ind_dates, ind_matrix)
    eth_skip1 = np.array([not np.isnan(d) and d < 0 for d in eth_deltas1])
    eth_deltas2 = compute_delta_scores(eth_trades_new2, ind_dates, ind_matrix)
    eth_skip2 = np.array([not np.isnan(d) and d < 0 for d in eth_deltas2])

    print(f"\n  Skip-neg-delta on thermocap<p70: {sum(eth_skip1)}/{len(eth_trades_new1)} skipped")
    print(f"  Skip-neg-delta on rainbow<p80:   {sum(eth_skip2)}/{len(eth_trades_new2)} skipped")

    # Simulate
    eth_r_nogate = simulate(eth_trades_no_gate, label="No gate")
    eth_r_old = simulate(eth_trades_old, label="Old: BTC ema_spread -0.002")
    eth_r_new1 = simulate(eth_trades_new1, label="New1: thermocap <p70")
    eth_r_new1_filt = simulate(eth_trades_new1, skip=eth_skip1, label="New1 + skip-neg-delta")
    eth_r_new2 = simulate(eth_trades_new2, label="New2: rainbow_band <p80")
    eth_r_new2_filt = simulate(eth_trades_new2, skip=eth_skip2, label="New2 + skip-neg-delta")

    # ETH hold
    first_ep = eth_h[4][0]
    last_ep = eth_h[4][-1]
    eth_hold_ret = (last_ep - first_ep) / first_ep * 100.0
    eth_hold_eq = INITIAL_EQUITY * (1 + eth_hold_ret / 100.0)
    eth_hold = {"label": "BUY & HOLD ETH", "return_pct": eth_hold_ret, "max_dd": -90.0,
                "ret_dd": abs(eth_hold_ret / 90.0), "sharpe": 0,
                "cagr": ((eth_hold_eq / INITIAL_EQUITY) ** (1/YEARS) - 1) * 100 if eth_hold_eq > 0 else 0,
                "win_rate": 0, "n_trades": 0, "n_skip": 0, "final": eth_hold_eq, "curve": []}

    eth_results = [eth_hold, eth_r_nogate, eth_r_old, eth_r_new1, eth_r_new1_filt, eth_r_new2, eth_r_new2_filt]
    print_comparison(eth_results, "Old: BTC ema_spread -0.002")

    # Per-trade equity
    print(f"\n  PER-TRADE EQUITY (ETH thermocap<p70 trades)")
    no_skip_e1 = np.zeros(len(eth_trades_new1), dtype=bool)
    print_equity_progression(eth_trades_new1,
        [eth_r_new1, eth_r_new1_filt],
        [no_skip_e1, eth_skip1])

    # ══════════════════════════════════════════
    # SUMMARY
    # ══════════════════════════════════════════
    print("\n" + "=" * 110)
    print("SUMMARY — BEST CONFIGS")
    print("=" * 110)

    print(f"""
  BTC:
    Old gate (ema_spread):     {btc_r_old['return_pct']:>+8,.0f}% | MaxDD {btc_r_old['max_dd']:.1f}% | Ret/DD {btc_r_old['ret_dd']:.1f}x | Sharpe {btc_r_old['sharpe']:.2f} | {btc_r_old['n_trades']} trades
    New gate (rainbow<p40):    {btc_r_new['return_pct']:>+8,.0f}% | MaxDD {btc_r_new['max_dd']:.1f}% | Ret/DD {btc_r_new['ret_dd']:.1f}x | Sharpe {btc_r_new['sharpe']:.2f} | {btc_r_new['n_trades']} trades
    New + skip-neg-delta:      {btc_r_new_filt['return_pct']:>+8,.0f}% | MaxDD {btc_r_new_filt['max_dd']:.1f}% | Ret/DD {btc_r_new_filt['ret_dd']:.1f}x | Sharpe {btc_r_new_filt['sharpe']:.2f} | {btc_r_new_filt['n_trades']} trades
    HOLD:                      {btc_hold['return_pct']:>+8,.0f}% | MaxDD ~-70%

  ETH:
    Old gate (BTC ema_spread): {eth_r_old['return_pct']:>+8,.0f}% | MaxDD {eth_r_old['max_dd']:.1f}% | Ret/DD {eth_r_old['ret_dd']:.1f}x | Sharpe {eth_r_old['sharpe']:.2f} | {eth_r_old['n_trades']} trades
    New gate (thermocap<p70):  {eth_r_new1['return_pct']:>+8,.0f}% | MaxDD {eth_r_new1['max_dd']:.1f}% | Ret/DD {eth_r_new1['ret_dd']:.1f}x | Sharpe {eth_r_new1['sharpe']:.2f} | {eth_r_new1['n_trades']} trades
    New1 + skip-neg-delta:     {eth_r_new1_filt['return_pct']:>+8,.0f}% | MaxDD {eth_r_new1_filt['max_dd']:.1f}% | Ret/DD {eth_r_new1_filt['ret_dd']:.1f}x | Sharpe {eth_r_new1_filt['sharpe']:.2f} | {eth_r_new1_filt['n_trades']} trades
    New gate (rainbow<p80):    {eth_r_new2['return_pct']:>+8,.0f}% | MaxDD {eth_r_new2['max_dd']:.1f}% | Ret/DD {eth_r_new2['ret_dd']:.1f}x | Sharpe {eth_r_new2['sharpe']:.2f} | {eth_r_new2['n_trades']} trades
    New2 + skip-neg-delta:     {eth_r_new2_filt['return_pct']:>+8,.0f}% | MaxDD {eth_r_new2_filt['max_dd']:.1f}% | Ret/DD {eth_r_new2_filt['ret_dd']:.1f}x | Sharpe {eth_r_new2_filt['sharpe']:.2f} | {eth_r_new2_filt['n_trades']} trades
    HOLD ETH:                  {eth_hold['return_pct']:>+8,.0f}% | MaxDD ~-90%
""")


if __name__ == "__main__":
    asyncio.run(main())

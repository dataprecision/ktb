"""Async PostgreSQL storage for cycle-top indicator data.

Fetches from 3 free APIs (CoinMetrics, Blockchain.info, Binance) and computes
25 cycle-top indicators. Stores daily values with lazy sync pattern.

No API keys required. All data sources are free/public.
"""

from __future__ import annotations

import json
import math
import time
import urllib.request
from datetime import datetime, timedelta, timezone

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ktb.models.cycle_indicator import CycleIndicator


# ─────────────────────────────────────────────────────────────
# Numpy helpers
# ─────────────────────────────────────────────────────────────

def _sma(data: np.ndarray, period: int) -> np.ndarray:
    """Simple moving average, tolerant of leading NaN values."""
    out = np.full_like(data, np.nan)
    n = len(data)
    if n < period:
        return out
    # Find first non-NaN to avoid cumsum NaN-poisoning
    first_valid = -1
    for i in range(n):
        if not np.isnan(data[i]):
            first_valid = i
            break
    if first_valid < 0 or (n - first_valid) < period:
        return out
    sub = data[first_valid:]
    cs = np.cumsum(sub)
    cs[period:] = cs[period:] - cs[:-period]
    out[first_valid + period - 1 : first_valid + len(sub)] = cs[period - 1 :] / period
    return out


def _rsi(close: np.ndarray, period: int = 14) -> np.ndarray:
    out = np.full_like(close, np.nan)
    delta = np.diff(close)
    gains = np.where(delta > 0, delta, 0.0)
    losses = np.where(delta < 0, -delta, 0.0)
    if len(gains) < period:
        return out
    avg_g = np.mean(gains[:period])
    avg_l = np.mean(losses[:period])
    if avg_l == 0:
        out[period] = 100.0
    else:
        out[period] = 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    for i in range(period, len(gains)):
        avg_g = (avg_g * (period - 1) + gains[i]) / period
        avg_l = (avg_l * (period - 1) + losses[i]) / period
        if avg_l == 0:
            out[i + 1] = 100.0
        else:
            out[i + 1] = 100.0 - 100.0 / (1.0 + avg_g / avg_l)
    return out


# ─────────────────────────────────────────────────────────────
# API fetchers (all free, no keys)
# ─────────────────────────────────────────────────────────────

def _fetch_binance_daily(symbol: str = "BTC/USDT", start: str = "2017-08-17") -> list:
    """Fetch daily OHLCV from Binance via ccxt (public endpoint)."""
    import ccxt

    exchange = ccxt.binance({"enableRateLimit": True})
    since = exchange.parse8601(f"{start}T00:00:00Z")
    all_candles: list = []
    while True:
        candles = exchange.fetch_ohlcv(symbol, "1d", since=since, limit=1000)
        if not candles:
            break
        all_candles.extend(candles)
        since = candles[-1][0] + 86400000
        if len(candles) < 1000:
            break
        time.sleep(0.2)
    return all_candles


def _fetch_coinmetrics(
    metrics: list[str],
    start: str = "2017-01-01",
    end: str | None = None,
) -> list[dict]:
    """Fetch daily metrics from CoinMetrics Community API (free, no key)."""
    if end is None:
        end = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d")
    metric_str = ",".join(metrics)
    url = (
        f"https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
        f"?assets=btc&metrics={metric_str}"
        f"&start_time={start}&end_time={end}"
        f"&frequency=1d&page_size=10000"
    )
    all_rows: list[dict] = []
    while url:
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read().decode())
        all_rows.extend(data.get("data", []))
        url = data.get("next_page_url", "")
        if url:
            time.sleep(0.5)
    return all_rows


def _fetch_blockchain_info(chart: str, start: str = "2017-01-01") -> list[dict]:
    """Fetch chart data from blockchain.info API (free, no key)."""
    start_dt = datetime.strptime(start, "%Y-%m-%d")
    days = (datetime.now() - start_dt).days + 30
    url = (
        f"https://api.blockchain.info/charts/{chart}"
        f"?timespan={days}days&format=json&sampled=false"
    )
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode())
    return data.get("values", [])


# ─────────────────────────────────────────────────────────────
# Indicator computation
# ─────────────────────────────────────────────────────────────

def compute_all_indicators(
    candles: list,
    cm_rows: list[dict],
    miner_rev: list[dict],
) -> list[dict]:
    """Compute all 25 indicators aligned to daily dates.

    Returns list of dicts ready for DB upsert, one per date.
    """
    # ── Build date-indexed lookups ──
    cm_by_date: dict[str, dict] = {}
    for row in cm_rows:
        cm_by_date[row["time"][:10]] = row

    mr_by_date: dict[str, float] = {}
    for row in miner_rev:
        d = datetime.utcfromtimestamp(row["x"]).strftime("%Y-%m-%d")
        mr_by_date[d] = float(row["y"])

    candle_by_date: dict[str, dict] = {}
    for c in candles:
        d = datetime.utcfromtimestamp(c[0] / 1000).strftime("%Y-%m-%d")
        candle_by_date[d] = {"ts": c[0], "o": c[1], "h": c[2], "l": c[3], "c": c[4], "v": c[5]}

    # ── Unified date list (union of all sources) ──
    all_dates = sorted(set(cm_by_date) | set(candle_by_date))
    n = len(all_dates)
    date_to_idx = {d: i for i, d in enumerate(all_dates)}

    # ── Extract price array from candles ──
    close = np.full(n, np.nan)
    timestamps = np.full(n, np.nan)
    for d, cd in candle_by_date.items():
        i = date_to_idx[d]
        close[i] = cd["c"]
        timestamps[i] = cd["ts"]

    # Forward-fill price for dates that have on-chain data but no Binance candle
    for i in range(1, n):
        if np.isnan(close[i]) and not np.isnan(close[i - 1]):
            close[i] = close[i - 1]

    # ── PRICE-DERIVED INDICATORS ──

    sma111 = _sma(close, 111)
    sma200 = _sma(close, 200)
    sma350 = _sma(close, 350)
    sma730 = _sma(close, 730)
    sma1460 = _sma(close, 1460)

    # 1. Pi Cycle
    sma350x2 = sma350 * 2.0
    pi_cycle = np.full(n, np.nan)
    v = ~np.isnan(sma111) & ~np.isnan(sma350x2) & (sma350x2 > 0)
    pi_cycle[v] = sma111[v] / sma350x2[v]

    # 2. Mayer Multiple
    mayer = np.full(n, np.nan)
    v = ~np.isnan(sma200) & (sma200 > 0)
    mayer[v] = close[v] / sma200[v]

    # 3. 2-Year MA Mult
    two_yr = np.full(n, np.nan)
    v = ~np.isnan(sma730) & (sma730 > 0)
    two_yr[v] = close[v] / sma730[v]

    # 4. 4-Year MA Mult
    four_yr = np.full(n, np.nan)
    v = ~np.isnan(sma1460) & (sma1460 > 0)
    four_yr[v] = close[v] / sma1460[v]

    # 5. RSI 22
    rsi22 = _rsi(close, 22)

    # 6. Rainbow Chart (log regression band 1-5)
    genesis_ms = 1230940800000.0
    rainbow = np.full(n, np.nan)
    # Fit regression on valid price data
    valid_mask = ~np.isnan(close) & (close > 0) & ~np.isnan(timestamps) & (timestamps > genesis_ms)
    if np.sum(valid_mask) > 100:
        days_arr = (timestamps[valid_mask] - genesis_ms) / 86400000.0
        log_d = np.log(days_arr)
        log_p = np.log(close[valid_mask])
        n_valid = len(log_d)
        sx, sy = np.sum(log_d), np.sum(log_p)
        sxy, sx2 = np.sum(log_d * log_p), np.sum(log_d * log_d)
        denom = n_valid * sx2 - sx * sx
        if denom != 0:
            slope = (n_valid * sxy - sx * sy) / denom
            intercept = (sy - slope * sx) / n_valid
            band_mults = np.array([0.5, 0.7, 0.9, 1.1, 1.4, 1.8, 2.3, 3.0, 4.0])
            for i in range(n):
                if not np.isnan(timestamps[i]) and timestamps[i] > genesis_ms and close[i] > 0:
                    d_i = (timestamps[i] - genesis_ms) / 86400000.0
                    fair = math.exp(intercept + slope * math.log(d_i))
                    if fair > 0:
                        ratio = close[i] / fair
                        bp = int(np.searchsorted(band_mults, ratio))
                        rainbow[i] = 1.0 + (bp / len(band_mults)) * 4.0

    # 7. 3-Month Annualized Ratio
    ann_3m = np.full(n, np.nan)
    for i in range(90, n):
        if close[i - 90] > 0 and close[i] > 0:
            r = close[i] / close[i - 90]
            if r > 0:
                ann_3m[i] = r ** (365.0 / 90.0) - 1.0

    # 8. Golden Ratio Multiplier
    fib_levels = np.array([1.6, 2.0, 3.0, 5.0, 8.0, 13.0, 21.0])
    golden = np.full(n, np.nan)
    for i in range(n):
        if not np.isnan(sma350[i]) and sma350[i] > 0 and close[i] > 0:
            band = 0
            for fl in fib_levels:
                if close[i] > sma350[i] * fl:
                    band += 1
                else:
                    break
            golden[i] = float(band)

    # ── ON-CHAIN INDICATORS ──

    mvrv = np.full(n, np.nan)
    mkt_cap = np.full(n, np.nan)
    iss_usd = np.full(n, np.nan)
    supply = np.full(n, np.nan)
    flow_in = np.full(n, np.nan)
    flow_out = np.full(n, np.nan)
    ex_supply_ntv = np.full(n, np.nan)
    miner_rev_arr = np.full(n, np.nan)
    # New arrays for network indicators
    adr_act = np.full(n, np.nan)
    adr_bal = np.full(n, np.nan)
    hash_rate = np.full(n, np.nan)
    fee_ntv = np.full(n, np.nan)
    tx_tfr_cnt = np.full(n, np.nan)
    cm_roi_1yr = np.full(n, np.nan)
    cm_roi_30d = np.full(n, np.nan)
    spot_vol = np.full(n, np.nan)

    for d, row in cm_by_date.items():
        i = date_to_idx.get(d)
        if i is None:
            continue
        for field, arr in [
            ("CapMVRVCur", mvrv), ("CapMrktCurUSD", mkt_cap),
            ("IssTotUSD", iss_usd), ("SplyCur", supply),
            ("FlowInExUSD", flow_in), ("FlowOutExUSD", flow_out),
            ("SplyExNtv", ex_supply_ntv),
            ("AdrActCnt", adr_act), ("AdrBalCnt", adr_bal),
            ("HashRate", hash_rate), ("FeeTotNtv", fee_ntv),
            ("TxTfrCnt", tx_tfr_cnt), ("ROI1yr", cm_roi_1yr),
            ("ROI30d", cm_roi_30d),
            ("volume_reported_spot_usd_1d", spot_vol),
        ]:
            val = row.get(field)
            if val is not None and val != "":
                try:
                    arr[i] = float(val)
                except (ValueError, TypeError):
                    pass

    for d, rev in mr_by_date.items():
        i = date_to_idx.get(d)
        if i is not None:
            miner_rev_arr[i] = rev

    # 9. MVRV Ratio (raw from CoinMetrics)
    # 10. MVRV Z-Score (rolling 365d)
    mvrv_mean = _sma(mvrv, 365)
    mvrv_std = np.full(n, np.nan)
    for i in range(364, n):
        window = mvrv[i - 364 : i + 1]
        valid = window[~np.isnan(window)]
        if len(valid) > 10:
            mvrv_std[i] = np.std(valid)
    mvrv_z = np.full(n, np.nan)
    v = ~np.isnan(mvrv) & ~np.isnan(mvrv_mean) & ~np.isnan(mvrv_std) & (mvrv_std > 0)
    mvrv_z[v] = (mvrv[v] - mvrv_mean[v]) / mvrv_std[v]

    # 11. NUPL
    nupl = np.full(n, np.nan)
    v = ~np.isnan(mvrv) & (mvrv > 0)
    nupl[v] = 1.0 - 1.0 / mvrv[v]

    # 12. Puell Multiple
    mr_365 = _sma(miner_rev_arr, 365)
    puell = np.full(n, np.nan)
    v = ~np.isnan(miner_rev_arr) & ~np.isnan(mr_365) & (mr_365 > 0)
    puell[v] = miner_rev_arr[v] / mr_365[v]

    # 13. S2F Multiple
    iss_30d = _sma(iss_usd, 30)
    s2f_mult = np.full(n, np.nan)
    for i in range(n):
        if (
            not np.isnan(supply[i])
            and not np.isnan(iss_30d[i])
            and iss_30d[i] > 0
            and not np.isnan(close[i])
            and close[i] > 0
        ):
            daily_btc = iss_30d[i] / close[i]
            if daily_btc > 0:
                s2f = supply[i] / (daily_btc * 365)
                model_p = math.exp(-1.84) * (s2f ** 3.36)
                if model_p > 0:
                    s2f_mult[i] = close[i] / model_p

    # 14. Exchange Net Flow %
    net_flow = np.full(n, np.nan)
    v = ~np.isnan(flow_in) & ~np.isnan(flow_out)
    net_flow[v] = flow_in[v] - flow_out[v]
    nf_30d = _sma(net_flow, 30)
    ex_netflow_pct = np.full(n, np.nan)
    v = ~np.isnan(nf_30d) & ~np.isnan(mkt_cap) & (mkt_cap > 0)
    ex_netflow_pct[v] = nf_30d[v] / mkt_cap[v] * 100

    # 15. Thermocap Multiple
    cum_mr = np.nancumsum(np.where(np.isnan(miner_rev_arr), 0, miner_rev_arr))
    cum_iss = np.nancumsum(np.where(np.isnan(iss_usd), 0, iss_usd))
    thermocap = np.full(n, np.nan)
    for i in range(n):
        cum = cum_mr[i] if cum_mr[i] > 0 else cum_iss[i]
        if not np.isnan(mkt_cap[i]) and cum > 0:
            thermocap[i] = mkt_cap[i] / cum

    # 16. Exchange Supply %
    ex_supply_pct = np.full(n, np.nan)
    v = ~np.isnan(ex_supply_ntv) & ~np.isnan(supply) & (supply > 0)
    ex_supply_pct[v] = ex_supply_ntv[v] / supply[v] * 100

    # ── NETWORK ACTIVITY INDICATORS ──

    # 17. Active Address Momentum: AdrActCnt / SMA(AdrActCnt, 365)
    adr_act_avg = _sma(adr_act, 365)
    active_addr_mom = np.full(n, np.nan)
    v = ~np.isnan(adr_act) & ~np.isnan(adr_act_avg) & (adr_act_avg > 0)
    active_addr_mom[v] = adr_act[v] / adr_act_avg[v]

    # 18. Address Balance Growth: AdrBalCnt / SMA(AdrBalCnt, 365)
    adr_bal_avg = _sma(adr_bal, 365)
    addr_bal_growth = np.full(n, np.nan)
    v = ~np.isnan(adr_bal) & ~np.isnan(adr_bal_avg) & (adr_bal_avg > 0)
    addr_bal_growth[v] = adr_bal[v] / adr_bal_avg[v]

    # 19. Hash Ribbon: SMA(HashRate, 30) / SMA(HashRate, 60)
    hr_30 = _sma(hash_rate, 30)
    hr_60 = _sma(hash_rate, 60)
    hash_ribbon_arr = np.full(n, np.nan)
    v = ~np.isnan(hr_30) & ~np.isnan(hr_60) & (hr_60 > 0)
    hash_ribbon_arr[v] = hr_30[v] / hr_60[v]

    # 20. Fee Multiple: FeeTotNtv / SMA(FeeTotNtv, 365)
    fee_avg = _sma(fee_ntv, 365)
    fee_mult = np.full(n, np.nan)
    v = ~np.isnan(fee_ntv) & ~np.isnan(fee_avg) & (fee_avg > 0)
    fee_mult[v] = fee_ntv[v] / fee_avg[v]

    # 21. Transfer Momentum: TxTfrCnt / SMA(TxTfrCnt, 365)
    tx_avg = _sma(tx_tfr_cnt, 365)
    tx_mom = np.full(n, np.nan)
    v = ~np.isnan(tx_tfr_cnt) & ~np.isnan(tx_avg) & (tx_avg > 0)
    tx_mom[v] = tx_tfr_cnt[v] / tx_avg[v]

    # 22. 1-Year ROI (direct from CoinMetrics)
    # 23. 30-Day ROI (direct from CoinMetrics)
    # (cm_roi_1yr and cm_roi_30d already populated)

    # 24. Volume Momentum: spot_vol / SMA(spot_vol, 365)
    vol_avg = _sma(spot_vol, 365)
    vol_mom = np.full(n, np.nan)
    v = ~np.isnan(spot_vol) & ~np.isnan(vol_avg) & (vol_avg > 0)
    vol_mom[v] = spot_vol[v] / vol_avg[v]

    # 25. NVM Ratio: MarketCap / AdrActCnt^1.5, normalized to its own 365d SMA
    nvm_raw = np.full(n, np.nan)
    v = ~np.isnan(mkt_cap) & ~np.isnan(adr_act) & (adr_act > 0)
    nvm_raw[v] = mkt_cap[v] / np.power(adr_act[v], 1.5)
    nvm_avg = _sma(nvm_raw, 365)
    nvm_ratio = np.full(n, np.nan)
    v = ~np.isnan(nvm_raw) & ~np.isnan(nvm_avg) & (nvm_avg > 0)
    nvm_ratio[v] = nvm_raw[v] / nvm_avg[v]

    # ── Build output rows ──
    results = []
    for i, d in enumerate(all_dates):
        # Skip dates with no data at all
        if np.isnan(close[i]) and np.isnan(mvrv[i]):
            continue

        row = {
            "symbol": "BTCUSDT",
            "date": datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=timezone.utc),
            "pi_cycle_ratio": _nan_to_none(pi_cycle[i]),
            "mayer_multiple": _nan_to_none(mayer[i]),
            "two_year_ma_mult": _nan_to_none(two_yr[i]),
            "four_year_ma_mult": _nan_to_none(four_yr[i]),
            "rsi_22": _nan_to_none(rsi22[i]),
            "rainbow_band": _nan_to_none(rainbow[i]),
            "ann_ratio_3m": _nan_to_none(ann_3m[i]),
            "golden_ratio_band": _nan_to_none(golden[i]),
            "mvrv_ratio": _nan_to_none(mvrv[i]),
            "mvrv_zscore": _nan_to_none(mvrv_z[i]),
            "nupl": _nan_to_none(nupl[i]),
            "puell_multiple": _nan_to_none(puell[i]),
            "s2f_multiple": _nan_to_none(s2f_mult[i]),
            "exchange_netflow_pct": _nan_to_none(ex_netflow_pct[i]),
            "thermocap_multiple": _nan_to_none(thermocap[i]),
            "exchange_supply_pct": _nan_to_none(ex_supply_pct[i]),
            "active_addr_mom": _nan_to_none(active_addr_mom[i]),
            "addr_bal_growth": _nan_to_none(addr_bal_growth[i]),
            "hash_ribbon": _nan_to_none(hash_ribbon_arr[i]),
            "fee_multiple": _nan_to_none(fee_mult[i]),
            "tx_momentum": _nan_to_none(tx_mom[i]),
            "roi_1yr": _nan_to_none(cm_roi_1yr[i]),
            "roi_30d": _nan_to_none(cm_roi_30d[i]),
            "vol_momentum": _nan_to_none(vol_mom[i]),
            "nvm_ratio": _nan_to_none(nvm_ratio[i]),
        }
        results.append(row)

    return results


def _nan_to_none(v: float) -> float | None:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return None
    return float(v)


# ─────────────────────────────────────────────────────────────
# Store class
# ─────────────────────────────────────────────────────────────

class CycleIndicatorStore:
    """Async PostgreSQL operations for cycle indicator data."""

    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_latest_date(self, symbol: str = "BTCUSDT") -> datetime | None:
        """Get the most recent date in the table for a symbol."""
        stmt = (
            select(func.max(CycleIndicator.date))
            .where(CycleIndicator.symbol == symbol)
        )
        result = await self.session.execute(stmt)
        return result.scalar()

    async def get_count(self, symbol: str = "BTCUSDT") -> int:
        """Get total row count for a symbol."""
        stmt = (
            select(func.count(CycleIndicator.id))
            .where(CycleIndicator.symbol == symbol)
        )
        result = await self.session.execute(stmt)
        return result.scalar() or 0

    async def get_indicators(
        self, symbol: str = "BTCUSDT",
    ) -> tuple[list[datetime], np.ndarray, list[str]]:
        """Return all cycle indicator data as (dates, matrix[n_days×25], column_names).

        The matrix has shape (n_days, 25) with NaN for missing values.
        Rows are ordered by date ascending.
        """
        column_names = [
            "pi_cycle_ratio", "mayer_multiple", "two_year_ma_mult", "four_year_ma_mult",
            "rsi_22", "rainbow_band", "ann_ratio_3m", "golden_ratio_band",
            "mvrv_ratio", "mvrv_zscore", "nupl", "puell_multiple",
            "s2f_multiple", "exchange_netflow_pct", "thermocap_multiple", "exchange_supply_pct",
            "active_addr_mom", "addr_bal_growth", "hash_ribbon", "fee_multiple",
            "tx_momentum", "roi_1yr", "roi_30d", "vol_momentum", "nvm_ratio",
        ]

        stmt = (
            select(CycleIndicator)
            .where(CycleIndicator.symbol == symbol)
            .order_by(CycleIndicator.date)
        )
        result = await self.session.execute(stmt)
        rows = result.scalars().all()

        if not rows:
            return [], np.empty((0, 25)), column_names

        dates = [r.date for r in rows]
        matrix = np.full((len(rows), 25), np.nan)
        for i, r in enumerate(rows):
            for j, col in enumerate(column_names):
                val = getattr(r, col, None)
                if val is not None:
                    matrix[i, j] = float(val)

        return dates, matrix, column_names

    async def bulk_upsert(
        self, rows: list[dict], batch_size: int = 500
    ) -> int:
        """Batch upsert indicator rows. ON CONFLICT updates all values."""
        if not rows:
            return 0

        total = 0
        for i in range(0, len(rows), batch_size):
            batch = rows[i : i + batch_size]
            stmt = pg_insert(CycleIndicator).values(batch)
            # Update all indicator columns on conflict (re-sync overwrites)
            update_cols = {
                col.name: stmt.excluded[col.name]
                for col in CycleIndicator.__table__.columns
                if col.name not in ("id", "symbol", "date")
            }
            stmt = stmt.on_conflict_do_update(
                constraint="uq_cycle_ind_symbol_date",
                set_=update_cols,
            )
            result = await self.session.execute(stmt)
            total += result.rowcount

        await self.session.commit()
        return total

    async def sync(self, full: bool = False) -> int:
        """Fetch data from APIs, compute indicators, upsert to DB.

        If full=False, only fetches data newer than latest DB date.
        If full=True, backfills entire history.
        """
        # Determine start date
        start = "2017-01-01"
        if not full:
            latest = await self.get_latest_date()
            if latest is not None:
                # Re-compute last 30 days to catch corrections
                start = (latest - timedelta(days=30)).strftime("%Y-%m-%d")

        print(f"Fetching Binance daily candles from {start}...")
        candles = _fetch_binance_daily(start=max(start, "2017-08-17"))
        print(f"  {len(candles)} candles")

        print("Fetching CoinMetrics on-chain data...")
        cm_metrics = [
            "CapMVRVCur", "CapMrktCurUSD", "IssTotUSD", "IssTotNtv",
            "SplyCur", "FlowInExUSD", "FlowOutExUSD", "AdrActCnt", "SplyExNtv",
            "AdrBalCnt", "HashRate", "FeeTotNtv", "TxTfrCnt",
            "ROI1yr", "ROI30d", "volume_reported_spot_usd_1d",
        ]
        cm_data = _fetch_coinmetrics(cm_metrics, start=start)
        print(f"  {len(cm_data)} rows ({len(cm_metrics)} metrics)")

        print("Fetching Blockchain.info miner revenue...")
        miner_data = _fetch_blockchain_info("miners-revenue", start=start)
        print(f"  {len(miner_data)} data points")

        print("Computing 25 indicators...")
        rows = compute_all_indicators(candles, cm_data, miner_data)
        print(f"  {len(rows)} daily rows computed")

        print("Upserting to database...")
        count = await self.bulk_upsert(rows)
        print(f"  {count} rows upserted")

        return count

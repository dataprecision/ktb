"""Trade-level analysis for EMA crossover strategies.

Runs the hybrid EMA crossover (daily direction + 12h timing), captures all
indicator values at each trade entry (computed at 12h level), and finds
indicator thresholds that best filter out losing trades.
"""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from itertools import combinations

import numpy as np

from ktb.analysis.momentum_strategies import (
    TFData,
    _resample_to_tf,
    compute_ema,
    resample_to_tf_ohlcv,
)
from ktb.indicators.engine import IndicatorEngine


def fetch_fear_greed() -> dict[str, int]:
    """Fetch Crypto Fear & Greed Index directly from API (sync).

    For use in standalone scripts outside an async context.
    CLI commands should use SentimentStore.get_fear_greed() instead
    which caches data in the database.

    Returns dict mapping "YYYY-MM-DD" to integer value (0-100).
    Published daily since 2018-02-01.
    Components: volatility 25%, volume 25%, social media 15%,
    BTC dominance 10%, Google Trends 10%, surveys 15%.
    """
    url = "https://api.alternative.me/fng/?limit=3000&format=json"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    resp = urllib.request.urlopen(req, timeout=30)
    data = json.loads(resp.read())
    result: dict[str, int] = {}
    for entry in data.get("data", []):
        ts = int(entry["timestamp"])
        date = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        result[date] = int(entry["value"])
    return result


def _lookup_daily_sentiment(
    timestamps: list,
    sentiment_data: dict[str, float],
) -> np.ndarray:
    """Build per-5m-bar sentiment lookup array from daily sentiment data.

    For each 5m bar, looks up the sentiment for that day. If missing,
    tries up to 4 previous days (handles weekends/gaps).
    Returns array of sentiment values (NaN where no data found).
    """
    n = len(timestamps)
    result = np.full(n, np.nan)
    cache: dict[str, float] = {}

    for i in range(n):
        ts = timestamps[i]
        date_str = ts.strftime("%Y-%m-%d") if hasattr(ts, "strftime") else str(ts)[:10]

        if date_str in cache:
            result[i] = cache[date_str]
            continue

        val = sentiment_data.get(date_str)
        if val is not None:
            cache[date_str] = val
            result[i] = val
            continue

        # Try previous days for gaps
        for offset in range(1, 5):
            prev = ts - timedelta(days=offset) if hasattr(ts, "strftime") else None
            if prev:
                prev_str = prev.strftime("%Y-%m-%d")
                val = sentiment_data.get(prev_str)
                if val is not None:
                    cache[date_str] = val
                    result[i] = val
                    break

    return result


# All indicator names we snapshot at each trade entry
INDICATOR_NAMES = [
    # ── Trend Indicators ──
    "adx",              # ADX(14) — trend strength
    "plus_di",          # +DI(14)
    "minus_di",         # -DI(14)
    "di_spread",        # plus_di - minus_di
    "ema_spread_pct",   # (ema9 - ema21) / ema21
    "ema200_dist_pct",  # (close - ema200) / ema200
    "macd",             # MACD line (EMA12 - EMA26)
    "macd_signal",      # MACD signal line
    "macd_hist",        # MACD histogram
    # ── Momentum Indicators ──
    "rsi",              # RSI(14)
    "stoch_k",          # Stochastic %K (14,3,3)
    "stoch_d",          # Stochastic %D
    "roc",              # Rate of Change (10-period)
    # ── Volatility Indicators ──
    "bb_width",         # Bollinger Band width
    "bb_position",      # (close - bb_lower) / (bb_upper - bb_lower)
    "atr",              # ATR(14)
    "atr_pct",          # atr / close
    "atr_ratio",        # atr / sma_atr_20
    # ── Volume Indicators ──
    "obv_slope",        # OBV 5-period slope (normalized)
    "volume_ratio",     # current_vol / sma_volume_20
    "volume_trend",     # avg vol last 5 periods / avg vol prev 5 periods
    "vwap_dist_pct",    # (close - vwap) / vwap
    # ── Derived / Slopes ──
    "adx_slope_5",      # adx[i] - adx[i-5]
    "rsi_slope_5",      # rsi[i] - rsi[i-5]
    "price_change_5",   # 5-period return %
    "price_change_10",  # 10-period return %
    "ema9_slope_5",     # (ema9[i] - ema9[i-5]) / ema9[i-5]
    "bb_width_change",  # bb_width[i] - bb_width[i-5]
    "macd_hist_slope",  # macd_hist[i] - macd_hist[i-3]
    "stoch_k_slope",    # stoch_k[i] - stoch_k[i-3]
]


@dataclass
class TradeDetail:
    """One trade with indicator snapshot at entry."""

    trade_num: int
    entry_tf_idx: int    # index into tf-level arrays
    exit_tf_idx: int
    entry_date: str
    exit_date: str
    entry_price: float
    exit_price: float
    return_pct: float
    is_win: bool
    holding_periods: int
    # Indicator values at entry (dict keyed by INDICATOR_NAMES)
    indicators: dict[str, float] = field(default_factory=dict)


@dataclass
class FilterRule:
    """A single indicator threshold rule for trade filtering."""

    indicator: str
    operator: str   # "<" or ">"
    threshold: float
    # When this filter says "take the trade":
    trades_taken: int
    wins_kept: int
    losses_removed: int
    losses_kept: int
    win_rate_filtered: float   # win rate among trades that pass the filter
    return_if_filtered: float  # sum of returns of trades that pass


@dataclass
class TradeAnalysis:
    """Full trade analysis result."""

    symbol: str
    total_trades: int
    wins: int
    losses: int
    avg_win_pct: float
    avg_loss_pct: float
    biggest_win_pct: float
    biggest_loss_pct: float

    trades: list[TradeDetail]

    # Best single-indicator filters
    single_filters: list[FilterRule]

    # Best combo filter
    best_combo: list[FilterRule]
    combo_trades_taken: int
    combo_wins_kept: int
    combo_losses_removed: int
    combo_win_rate: float
    combo_return: float


def _safe_float(val) -> float:
    """Convert to float, return NaN if not possible."""
    try:
        v = float(val)
        return v if not np.isnan(v) else np.nan
    except (TypeError, ValueError):
        return np.nan


def compute_tf_indicators(
    tf_data: TFData,
) -> dict[str, np.ndarray]:
    """Compute all ~30 indicators on any-timeframe OHLCV data.

    Args:
        tf_data: TFData with full OHLCV at the desired timeframe.

    Returns:
        dict of all indicator arrays keyed by INDICATOR_NAMES.
    """
    engine = IndicatorEngine()
    ind = engine.compute_full(
        tf_data.opens, tf_data.highs, tf_data.lows,
        tf_data.closes, tf_data.volumes,
    )
    n = len(tf_data.closes)
    closes = tf_data.closes
    volumes = tf_data.volumes

    derived: dict[str, np.ndarray] = {}

    # ── Raw from engine ──
    derived["adx"] = ind.adx
    derived["rsi"] = ind.rsi
    derived["plus_di"] = ind.plus_di
    derived["minus_di"] = ind.minus_di
    derived["bb_width"] = ind.bb_width
    derived["atr"] = ind.atr
    derived["macd"] = ind.macd
    derived["macd_signal"] = ind.macd_signal
    derived["macd_hist"] = ind.macd_hist
    derived["stoch_k"] = ind.stoch_k
    derived["stoch_d"] = ind.stoch_d
    derived["roc"] = ind.roc

    # ── DI spread ──
    di_spread = np.full(n, np.nan)
    valid = ~np.isnan(ind.plus_di) & ~np.isnan(ind.minus_di)
    di_spread[valid] = ind.plus_di[valid] - ind.minus_di[valid]
    derived["di_spread"] = di_spread

    # ── EMA spread % ──
    ema_spread = np.full(n, np.nan)
    valid = ~np.isnan(ind.ema_9) & ~np.isnan(ind.ema_21) & (ind.ema_21 > 0)
    ema_spread[valid] = (ind.ema_9[valid] - ind.ema_21[valid]) / ind.ema_21[valid]
    derived["ema_spread_pct"] = ema_spread

    # ── EMA200 distance % ──
    ema200_dist = np.full(n, np.nan)
    valid = ~np.isnan(ind.ema_200) & (ind.ema_200 > 0)
    ema200_dist[valid] = (closes[valid] - ind.ema_200[valid]) / ind.ema_200[valid]
    derived["ema200_dist_pct"] = ema200_dist

    # ── BB position (0=lower, 1=upper) ──
    bb_pos = np.full(n, np.nan)
    bb_range = ind.bb_upper - ind.bb_lower
    valid = ~np.isnan(bb_range) & (bb_range > 0)
    bb_pos[valid] = (closes[valid] - ind.bb_lower[valid]) / bb_range[valid]
    derived["bb_position"] = bb_pos

    # ── ATR as % of price ──
    atr_pct = np.full(n, np.nan)
    valid = ~np.isnan(ind.atr) & (closes > 0)
    atr_pct[valid] = ind.atr[valid] / closes[valid]
    derived["atr_pct"] = atr_pct

    # ── Volume ratio ──
    vol_ratio = np.full(n, np.nan)
    valid = ~np.isnan(ind.sma_volume_20) & (ind.sma_volume_20 > 0)
    vol_ratio[valid] = volumes[valid] / ind.sma_volume_20[valid]
    derived["volume_ratio"] = vol_ratio

    # ── ATR ratio ──
    atr_ratio = np.full(n, np.nan)
    valid = ~np.isnan(ind.atr) & ~np.isnan(ind.sma_atr_20) & (ind.sma_atr_20 > 0)
    atr_ratio[valid] = ind.atr[valid] / ind.sma_atr_20[valid]
    derived["atr_ratio"] = atr_ratio

    # ── Slopes and changes (using period-based lookback, not "day") ──
    # ADX slope 5-period
    adx_slope = np.full(n, np.nan)
    for i in range(5, n):
        if not np.isnan(ind.adx[i]) and not np.isnan(ind.adx[i - 5]):
            adx_slope[i] = ind.adx[i] - ind.adx[i - 5]
    derived["adx_slope_5"] = adx_slope

    # RSI slope 5-period
    rsi_slope = np.full(n, np.nan)
    for i in range(5, n):
        if not np.isnan(ind.rsi[i]) and not np.isnan(ind.rsi[i - 5]):
            rsi_slope[i] = ind.rsi[i] - ind.rsi[i - 5]
    derived["rsi_slope_5"] = rsi_slope

    # Price change 5-period
    pc5 = np.full(n, np.nan)
    for i in range(5, n):
        if closes[i - 5] > 0:
            pc5[i] = (closes[i] - closes[i - 5]) / closes[i - 5] * 100
    derived["price_change_5"] = pc5

    # Price change 10-period
    pc10 = np.full(n, np.nan)
    for i in range(10, n):
        if closes[i - 10] > 0:
            pc10[i] = (closes[i] - closes[i - 10]) / closes[i - 10] * 100
    derived["price_change_10"] = pc10

    # EMA9 slope 5-period
    ema9_slope = np.full(n, np.nan)
    for i in range(5, n):
        if not np.isnan(ind.ema_9[i]) and not np.isnan(ind.ema_9[i - 5]) and ind.ema_9[i - 5] > 0:
            ema9_slope[i] = (ind.ema_9[i] - ind.ema_9[i - 5]) / ind.ema_9[i - 5]
    derived["ema9_slope_5"] = ema9_slope

    # BB width change 5-period
    bbw_change = np.full(n, np.nan)
    for i in range(5, n):
        if not np.isnan(ind.bb_width[i]) and not np.isnan(ind.bb_width[i - 5]):
            bbw_change[i] = ind.bb_width[i] - ind.bb_width[i - 5]
    derived["bb_width_change"] = bbw_change

    # MACD histogram slope 3-period
    macd_hist_slope = np.full(n, np.nan)
    for i in range(3, n):
        if not np.isnan(ind.macd_hist[i]) and not np.isnan(ind.macd_hist[i - 3]):
            macd_hist_slope[i] = ind.macd_hist[i] - ind.macd_hist[i - 3]
    derived["macd_hist_slope"] = macd_hist_slope

    # Stochastic %K slope 3-period
    stoch_k_slope = np.full(n, np.nan)
    for i in range(3, n):
        if not np.isnan(ind.stoch_k[i]) and not np.isnan(ind.stoch_k[i - 3]):
            stoch_k_slope[i] = ind.stoch_k[i] - ind.stoch_k[i - 3]
    derived["stoch_k_slope"] = stoch_k_slope

    # Volume trend (avg last 5 / avg prev 5)
    vol_trend = np.full(n, np.nan)
    for i in range(10, n):
        recent = np.mean(volumes[i - 4: i + 1])
        prev = np.mean(volumes[i - 9: i - 4])
        if prev > 0:
            vol_trend[i] = recent / prev
    derived["volume_trend"] = vol_trend

    # OBV slope 5-period (normalized)
    obv_slope = np.full(n, np.nan)
    for i in range(5, n):
        if not np.isnan(ind.obv[i]) and not np.isnan(ind.obv[i - 5]):
            denom = abs(ind.obv[i - 5]) if ind.obv[i - 5] != 0 else 1.0
            obv_slope[i] = (ind.obv[i] - ind.obv[i - 5]) / denom
    derived["obv_slope"] = obv_slope

    # VWAP distance %
    vwap_dist = np.full(n, np.nan)
    valid = ~np.isnan(ind.vwap) & (ind.vwap > 0)
    vwap_dist[valid] = (closes[valid] - ind.vwap[valid]) / ind.vwap[valid]
    derived["vwap_dist_pct"] = vwap_dist

    return derived


def extract_hybrid_trades(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    gate_signal: np.ndarray,
    tf_indicators: dict[str, np.ndarray],
    tf_data: TFData,
    fast_period: int = 9,
    slow_period: int = 21,
    fine_tf_minutes: int = 720,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,
) -> list[TradeDetail]:
    """Run hybrid EMA crossover and extract trades with indicator snapshots.

    Replicates the hybrid logic: daily direction + fine-TF timing.
    Snapshots all indicators at the fine-TF level at trade entry.
    """
    n = len(timestamps_5m)

    # Resample to daily for direction signal
    daily_keys, daily_groups, daily_closes, daily_key_to_idx = _resample_to_tf(
        timestamps_5m, closes_5m, 1440,
    )
    daily_fast = compute_ema(daily_closes, fast_period)
    daily_slow = compute_ema(daily_closes, slow_period)

    # Resample to fine TF for timing signal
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

    trades: list[TradeDetail] = []
    holding = False
    entry_price = 0.0
    entry_fine_idx = 0
    entry_date = ""
    trade_num = 0

    daily_bullish = False
    fine_bullish = False
    current_daily: str | None = None
    current_fine: str | None = None
    current_fine_idx = -1

    for i in range(warmup_bars, n):
        c = float(closes_5m[i])
        on = bool(gate_signal[i])

        # Update daily EMA state
        dk = bar_daily_key[i]
        if dk != current_daily:
            current_daily = dk
            didx = daily_key_to_idx.get(dk, -1)
            if didx > 0:
                f = daily_fast[didx - 1]
                s = daily_slow[didx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    daily_bullish = f > s

        # Update fine-TF EMA state
        fk = bar_fine_key[i]
        if fk != current_fine:
            current_fine = fk
            fidx = fine_key_to_idx.get(fk, -1)
            current_fine_idx = fidx
            if fidx > 0:
                f = fine_fast[fidx - 1]
                s = fine_slow[fidx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    fine_bullish = f > s

        # ── Macro OFF: exit ──
        if not on and holding:
            trade_num += 1
            ret = (c - entry_price) / entry_price * 100
            ret_after_fees = ret - (fee_rate * 100 * 2)
            exit_fine_idx = current_fine_idx - 1 if current_fine_idx > 0 else current_fine_idx
            trades.append(_make_trade(
                trade_num, entry_fine_idx, exit_fine_idx,
                entry_date, fk or "", entry_price, c,
                ret_after_fees, tf_indicators, tf_data,
            ))
            holding = False

        # ── ON + holding + either signal bearish: fast exit ──
        elif on and holding and (not fine_bullish or not daily_bullish):
            trade_num += 1
            ret = (c - entry_price) / entry_price * 100
            ret_after_fees = ret - (fee_rate * 100 * 2)
            exit_fine_idx = current_fine_idx - 1 if current_fine_idx > 0 else current_fine_idx
            trades.append(_make_trade(
                trade_num, entry_fine_idx, exit_fine_idx,
                entry_date, fk or "", entry_price, c,
                ret_after_fees, tf_indicators, tf_data,
            ))
            holding = False

        # ── ON + both bullish + not holding: enter ──
        elif on and not holding and daily_bullish and fine_bullish:
            entry_price = c
            entry_fine_idx = current_fine_idx - 1 if current_fine_idx > 0 else current_fine_idx
            entry_date = fk or ""
            holding = True

    # Close final trade
    if holding:
        trade_num += 1
        c = float(closes_5m[-1])
        ret = (c - entry_price) / entry_price * 100
        ret_after_fees = ret - (fee_rate * 100 * 2)
        exit_fine_idx = len(tf_data.tf_keys) - 1
        trades.append(_make_trade(
            trade_num, entry_fine_idx, exit_fine_idx,
            entry_date, tf_data.tf_keys[-1], entry_price, c,
            ret_after_fees, tf_indicators, tf_data,
        ))

    return trades


def _make_trade(
    trade_num: int,
    entry_tf_idx: int,
    exit_tf_idx: int,
    entry_date: str,
    exit_date: str,
    entry_price: float,
    exit_price: float,
    return_pct: float,
    tf_indicators: dict[str, np.ndarray],
    tf_data: TFData,
) -> TradeDetail:
    """Create a TradeDetail with indicator snapshot at entry."""
    holding_periods = max(1, exit_tf_idx - entry_tf_idx)

    # Snapshot all indicators at entry period
    indicators: dict[str, float] = {}
    idx = entry_tf_idx
    if 0 <= idx < len(tf_data.closes):
        for name in INDICATOR_NAMES:
            arr = tf_indicators.get(name)
            if arr is not None and idx < len(arr):
                indicators[name] = _safe_float(arr[idx])
            else:
                indicators[name] = np.nan
    else:
        for name in INDICATOR_NAMES:
            indicators[name] = np.nan

    return TradeDetail(
        trade_num=trade_num,
        entry_tf_idx=entry_tf_idx,
        exit_tf_idx=exit_tf_idx,
        entry_date=entry_date,
        exit_date=exit_date,
        entry_price=round(entry_price, 2),
        exit_price=round(exit_price, 2),
        return_pct=round(return_pct, 2),
        is_win=return_pct > 0,
        holding_periods=holding_periods,
        indicators=indicators,
    )


def find_trade_filters(
    trades: list[TradeDetail],
    symbol: str = "",
) -> TradeAnalysis:
    """Analyze trades and find indicator filters to remove losers.

    For each indicator, tests thresholds that best predict losing trades.
    Goal: find rules where "if indicator violates threshold, skip this trade"
    removes many losers while keeping most winners.
    """
    wins = [t for t in trades if t.is_win]
    losses = [t for t in trades if not t.is_win]

    win_returns = [t.return_pct for t in wins]
    loss_returns = [t.return_pct for t in losses]

    avg_win = float(np.mean(win_returns)) if win_returns else 0.0
    avg_loss = float(np.mean(loss_returns)) if loss_returns else 0.0
    biggest_win = max(win_returns) if win_returns else 0.0
    biggest_loss = min(loss_returns) if loss_returns else 0.0

    # For each indicator, find the threshold that best separates wins from losses
    all_filters: list[FilterRule] = []

    for ind_name in INDICATOR_NAMES:
        win_vals = [t.indicators.get(ind_name, np.nan) for t in wins]
        loss_vals = [t.indicators.get(ind_name, np.nan) for t in losses]

        # Remove NaN
        win_vals = [v for v in win_vals if not np.isnan(v)]
        loss_vals = [v for v in loss_vals if not np.isnan(v)]

        if len(win_vals) < 2 or len(loss_vals) < 2:
            continue

        all_vals = sorted(win_vals + loss_vals)

        # Generate candidate thresholds
        thresholds = set()
        for i in range(len(all_vals) - 1):
            thresholds.add((all_vals[i] + all_vals[i + 1]) / 2)
        # Also try percentiles
        for pct in [10, 25, 50, 75, 90]:
            thresholds.add(float(np.percentile(win_vals, pct)))
            thresholds.add(float(np.percentile(loss_vals, pct)))

        for op in ["<", ">"]:
            for thresh in thresholds:
                wins_pass = sum(
                    1 for v in win_vals
                    if (v < thresh if op == "<" else v > thresh)
                )
                losses_pass = sum(
                    1 for v in loss_vals
                    if (v < thresh if op == "<" else v > thresh)
                )
                losses_blocked = len(loss_vals) - losses_pass
                trades_taken = wins_pass + losses_pass
                if trades_taken == 0 or wins_pass == 0:
                    continue

                wr = wins_pass / trades_taken * 100

                # Compute return if we only took filtered trades
                filtered_return = sum(
                    t.return_pct for t in trades
                    if not np.isnan(t.indicators.get(ind_name, np.nan))
                    and (
                        t.indicators[ind_name] < thresh
                        if op == "<"
                        else t.indicators[ind_name] > thresh
                    )
                )

                all_filters.append(FilterRule(
                    indicator=ind_name,
                    operator=op,
                    threshold=round(thresh, 6),
                    trades_taken=trades_taken,
                    wins_kept=wins_pass,
                    losses_removed=losses_blocked,
                    losses_kept=losses_pass,
                    win_rate_filtered=round(wr, 1),
                    return_if_filtered=round(filtered_return, 2),
                ))

    # Rank by: most losses removed while keeping >= 60% of wins
    n_wins = len(wins)
    min_wins_kept = max(1, int(n_wins * 0.6))

    good_filters = [
        f for f in all_filters
        if f.wins_kept >= min_wins_kept
    ]
    good_filters.sort(key=lambda f: (f.losses_removed, f.win_rate_filtered), reverse=True)
    top_singles = good_filters[:20]

    # Find best 2-rule combo
    best_combo, combo_stats = _find_best_combo(trades, top_singles[:10], wins, losses)

    return TradeAnalysis(
        symbol=symbol,
        total_trades=len(trades),
        wins=len(wins),
        losses=len(losses),
        avg_win_pct=round(avg_win, 2),
        avg_loss_pct=round(avg_loss, 2),
        biggest_win_pct=round(biggest_win, 2),
        biggest_loss_pct=round(biggest_loss, 2),
        trades=trades,
        single_filters=top_singles,
        best_combo=best_combo,
        combo_trades_taken=combo_stats[0],
        combo_wins_kept=combo_stats[1],
        combo_losses_removed=combo_stats[2],
        combo_win_rate=combo_stats[3],
        combo_return=combo_stats[4],
    )


def _find_best_combo(
    trades: list[TradeDetail],
    candidates: list[FilterRule],
    wins: list[TradeDetail],
    losses: list[TradeDetail],
) -> tuple[list[FilterRule], tuple[int, int, int, float, float]]:
    """Find the best 2-rule combination filter."""
    if len(candidates) < 2:
        return [], (0, 0, 0, 0.0, 0.0)

    best_score = -1.0
    best_combo: list[FilterRule] = []
    best_stats = (0, 0, 0, 0.0, 0.0)

    n_wins = len(wins)
    min_wins_kept = max(1, int(n_wins * 0.6))

    for r1, r2 in combinations(candidates, 2):
        if r1.indicator == r2.indicator:
            continue

        wins_pass = 0
        losses_pass = 0
        filtered_return = 0.0

        for t in trades:
            v1 = t.indicators.get(r1.indicator, np.nan)
            v2 = t.indicators.get(r2.indicator, np.nan)
            if np.isnan(v1) or np.isnan(v2):
                continue

            pass_r1 = (v1 < r1.threshold) if r1.operator == "<" else (v1 > r1.threshold)
            pass_r2 = (v2 < r2.threshold) if r2.operator == "<" else (v2 > r2.threshold)

            if pass_r1 and pass_r2:
                if t.is_win:
                    wins_pass += 1
                else:
                    losses_pass += 1
                filtered_return += t.return_pct

        losses_removed = len(losses) - losses_pass
        total_taken = wins_pass + losses_pass

        if total_taken == 0 or wins_pass < min_wins_kept:
            continue

        wr = wins_pass / total_taken * 100

        # Score: prioritize removing losses while keeping wins
        score = losses_removed * 10 + wr + filtered_return * 0.01

        if score > best_score:
            best_score = score
            best_combo = [r1, r2]
            best_stats = (
                total_taken,
                wins_pass,
                losses_removed,
                round(wr, 1),
                round(filtered_return, 2),
            )

    return best_combo, best_stats


# ── Deep Trade Analysis (intra-trade drawdown + stop loss testing) ────


@dataclass
class DeepTradeDetail:
    """One trade with full intra-trade price action stats."""

    trade_num: int
    entry_date: str
    exit_date: str
    entry_price: float
    exit_price: float
    return_pct: float
    is_win: bool
    holding_bars: int  # 5m bars held

    # Intra-trade stats
    peak_price: float       # highest price during trade
    trough_price: float     # lowest price during trade
    peak_profit_pct: float  # best unrealized profit %
    mae_pct: float          # Maximum Adverse Excursion (worst dip from entry)
    bars_to_mae: int        # 5m bars from entry to worst dip
    hours_to_mae: float     # hours from entry to worst dip

    # Key indicators at entry (13 key ones for quick display)
    key_indicators: dict[str, float] = field(default_factory=dict)

    # Full indicator snapshots (all 30) at entry and exit
    all_entry_indicators: dict[str, float] = field(default_factory=dict)
    all_exit_indicators: dict[str, float] = field(default_factory=dict)

    # Signal strength: fraction of bullish conditions met at entry (0.0 to 1.0)
    signal_strength: float = 0.0

    # Exit reason
    exit_reason: str = ""


@dataclass
class StopLossResult:
    """Result of applying a stop loss level to all trades."""

    stop_pct: float
    total_trades: int
    stopped_out: int     # trades that hit the stop
    wins_killed: int     # winners that would have been stopped early
    losses_cut: int      # losers that were stopped (saved from worse)
    avg_stopped_loss: float  # avg return of stopped trades
    final_equity: float
    total_return_pct: float
    max_drawdown_pct: float
    win_rate: float


def extract_deep_trades(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    lows_5m: np.ndarray,
    highs_5m: np.ndarray,
    gate_signal: np.ndarray,
    tf_indicators: dict[str, np.ndarray],
    tf_data: TFData,
    filters: list[tuple[str, str, float]],
    fast_period: int = 9,
    slow_period: int = 21,
    fine_tf_minutes: int = 720,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,
    daily_sentiment: dict[str, float] | None = None,
    sentiment_max: float | None = None,
) -> list[DeepTradeDetail]:
    """Run BB-filtered hybrid and capture intra-trade price action.

    Args:
        daily_sentiment: Optional dict of {YYYY-MM-DD: value} for daily
            sentiment data (e.g. Fear & Greed Index).
        sentiment_max: If set, only enter trades when sentiment < this value.
            Requires daily_sentiment to be provided.
    """
    n = len(timestamps_5m)
    timestamps_list = list(timestamps_5m)

    # Pre-compute sentiment lookup if provided
    sentiment_arr: np.ndarray | None = None
    if daily_sentiment is not None and sentiment_max is not None:
        sentiment_arr = _lookup_daily_sentiment(timestamps_list, daily_sentiment)

    # Daily direction
    daily_keys, daily_groups, daily_closes, daily_key_to_idx = _resample_to_tf(
        timestamps_5m, closes_5m, 1440,
    )
    daily_fast = compute_ema(daily_closes, fast_period)
    daily_slow = compute_ema(daily_closes, slow_period)

    # Fine TF timing
    fine_keys, fine_groups, fine_closes, fine_key_to_idx = _resample_to_tf(
        timestamps_5m, closes_5m, fine_tf_minutes,
    )
    fine_fast = compute_ema(fine_closes, fast_period)
    fine_slow = compute_ema(fine_closes, slow_period)

    # Per-bar lookups
    bar_daily_key = [None] * n
    for key, indices in daily_groups.items():
        for idx in indices:
            bar_daily_key[idx] = key

    bar_fine_key: list[str | None] = [None] * n
    for key, indices in fine_groups.items():
        for idx in indices:
            bar_fine_key[idx] = key

    trades: list[DeepTradeDetail] = []
    holding = False
    entry_price = 0.0
    entry_bar = 0
    entry_date = ""
    entry_fine_idx = -1  # fine-TF index at entry
    trade_num = 0

    # Intra-trade tracking
    peak_price = 0.0
    trough_price = float("inf")
    mae_bar = 0

    daily_bullish = False
    fine_bullish = False
    current_daily: str | None = None
    current_fine: str | None = None
    current_fine_idx = -1

    KEY_INDICATORS = [
        "adx", "rsi", "bb_position", "bb_width", "di_spread",
        "ema_spread_pct", "macd_hist", "stoch_k", "roc", "atr_pct",
        "volume_ratio", "rsi_slope_5", "ema9_slope_5",
    ]

    def _snapshot_key_indicators(fidx: int) -> dict[str, float]:
        out: dict[str, float] = {}
        idx = fidx
        if idx < 0:
            return out
        for name in KEY_INDICATORS:
            arr = tf_indicators.get(name)
            if arr is not None and idx < len(arr):
                out[name] = _safe_float(arr[idx])
        return out

    def _snapshot_all_indicators(fidx: int) -> dict[str, float]:
        out: dict[str, float] = {}
        if fidx < 0:
            return out
        for name in INDICATOR_NAMES:
            arr = tf_indicators.get(name)
            if arr is not None and fidx < len(arr):
                out[name] = _safe_float(arr[fidx])
            else:
                out[name] = np.nan
        return out

    def _compute_signal_strength(indicators: dict[str, float]) -> float:
        """Compute bullish signal strength from 0.0 to 1.0."""
        conditions = [
            indicators.get("adx", 0) > 25,              # strong trend
            50 < indicators.get("rsi", 0) < 70,          # bullish, not overbought
            indicators.get("di_spread", 0) > 0,          # bullish DI
            indicators.get("macd_hist", 0) > 0,          # bullish MACD
            indicators.get("ema_spread_pct", 0) > 0,     # EMA9 > EMA21
            indicators.get("bb_position", 0) > 0.5,      # above BB midline
            indicators.get("stoch_k", 0) > 50,           # bullish stochastic
            indicators.get("roc", 0) > 0,                # positive momentum
            indicators.get("volume_ratio", 0) > 1,       # above avg volume
            indicators.get("rsi_slope_5", 0) > 0,        # improving momentum
            indicators.get("ema9_slope_5", 0) > 0,       # upward acceleration
        ]
        return sum(conditions) / len(conditions)

    def _close_trade(exit_price: float, exit_bar: int, exit_date: str,
                     reason: str) -> DeepTradeDetail:
        nonlocal trade_num
        trade_num += 1
        ret = (exit_price - entry_price) / entry_price * 100
        ret_after_fees = ret - (fee_rate * 100 * 2)
        holding_bars = exit_bar - entry_bar
        peak_prof = (peak_price - entry_price) / entry_price * 100
        mae = (trough_price - entry_price) / entry_price * 100
        bars_mae = mae_bar - entry_bar
        hours_mae = bars_mae * 5 / 60

        entry_fidx = entry_fine_idx
        exit_fidx = current_fine_idx - 1 if current_fine_idx > 0 else -1

        entry_all = _snapshot_all_indicators(entry_fidx)
        exit_all = _snapshot_all_indicators(exit_fidx)
        sig_strength = _compute_signal_strength(entry_all)

        return DeepTradeDetail(
            trade_num=trade_num,
            entry_date=entry_date,
            exit_date=exit_date,
            entry_price=round(entry_price, 2),
            exit_price=round(exit_price, 2),
            return_pct=round(ret_after_fees, 2),
            is_win=ret_after_fees > 0,
            holding_bars=holding_bars,
            peak_price=round(peak_price, 2),
            trough_price=round(trough_price, 2),
            peak_profit_pct=round(peak_prof, 2),
            mae_pct=round(mae, 2),
            bars_to_mae=bars_mae,
            hours_to_mae=round(hours_mae, 1),
            key_indicators=_snapshot_key_indicators(entry_fidx),
            all_entry_indicators=entry_all,
            all_exit_indicators=exit_all,
            signal_strength=round(sig_strength, 3),
            exit_reason=reason,
        )

    for i in range(warmup_bars, n):
        c = float(closes_5m[i])
        lo = float(lows_5m[i])
        hi = float(highs_5m[i])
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
            current_fine_idx = fidx
            if fidx > 0:
                f = fine_fast[fidx - 1]
                s = fine_slow[fidx - 1]
                if not np.isnan(f) and not np.isnan(s):
                    fine_bullish = f > s

        # Track intra-trade price action
        if holding:
            if hi > peak_price:
                peak_price = hi
            if lo < trough_price:
                trough_price = lo
                mae_bar = i

        # Macro OFF: exit
        if not on and holding:
            trades.append(_close_trade(c, i, fk or "", "macro_off"))
            holding = False

        # ON + holding + either bearish: exit
        elif on and holding and (not fine_bullish or not daily_bullish):
            reason = "daily_bearish" if not daily_bullish else "12h_bearish"
            trades.append(_close_trade(c, i, fk or "", reason))
            holding = False

        # ON + both bullish + not holding: check filters, enter
        elif on and not holding and daily_bullish and fine_bullish:
            fidx = tf_data.tf_key_to_idx.get(fk, -1)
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

            # Sentiment filter (e.g. Fear & Greed < threshold)
            if filters_pass and sentiment_arr is not None:
                sv = sentiment_arr[i]
                if not np.isnan(sv) and sv >= sentiment_max:
                    filters_pass = False

            if filters_pass:
                entry_price = c
                entry_bar = i
                entry_date = fk or ""
                entry_fine_idx = current_fine_idx - 1 if current_fine_idx > 0 else -1
                peak_price = hi
                trough_price = lo
                mae_bar = i
                holding = True

    if holding:
        c = float(closes_5m[-1])
        trades.append(_close_trade(c, n - 1, "end", "end_of_data"))

    return trades


def test_stop_losses(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    lows_5m: np.ndarray,
    highs_5m: np.ndarray,
    gate_signal: np.ndarray,
    tf_indicators: dict[str, np.ndarray],
    tf_data: TFData,
    filters: list[tuple[str, str, float]],
    stop_levels: list[float],
    fast_period: int = 9,
    slow_period: int = 21,
    fine_tf_minutes: int = 720,
    capital: float = 1200.0,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,
    daily_sentiment: dict[str, float] | None = None,
    sentiment_max: float | None = None,
) -> list[StopLossResult]:
    """Test multiple stop loss levels on the filtered hybrid strategy.

    For each stop level, runs the full backtest with an additional exit rule:
    if close drops stop_pct% from entry price, sell immediately.
    After stop, can re-enter on next period where all conditions are met.

    Args:
        daily_sentiment: Optional dict of {YYYY-MM-DD: value} for daily
            sentiment data (e.g. Fear & Greed Index).
        sentiment_max: If set, only enter trades when sentiment < this value.
    """
    results = []

    # Pre-compute sentiment lookup if provided
    timestamps_list = list(timestamps_5m)
    sentiment_arr: np.ndarray | None = None
    if daily_sentiment is not None and sentiment_max is not None:
        sentiment_arr = _lookup_daily_sentiment(timestamps_list, daily_sentiment)

    # Pre-compute shared signals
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

    n = len(timestamps_5m)
    bar_daily_key = [None] * n
    for key, indices in daily_groups.items():
        for idx in indices:
            bar_daily_key[idx] = key

    bar_fine_key: list[str | None] = [None] * n
    for key, indices in fine_groups.items():
        for idx in indices:
            bar_fine_key[idx] = key

    for stop_pct in stop_levels:
        usdt = capital
        btc = 0.0
        holding = False
        entry_price = 0.0
        total_fees = 0.0
        num_trades = 0
        wins = 0
        stopped_out = 0
        wins_killed = 0
        losses_cut = 0

        equity_curve: list[float] = []
        peak_equity = capital
        max_dd = 0.0

        daily_bullish = False
        fine_bullish = False
        current_daily: str | None = None
        current_fine: str | None = None

        # Track if this trade would have been a winner without stop
        # We'll approximate: if entry_price is set and trade gets stopped,
        # we note it. We can't know the full counterfactual perfectly,
        # but we can check the deep trades list for reference.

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

            # Stop loss check (before other exits)
            if holding:
                dd_from_entry = (c - entry_price) / entry_price * 100
                if dd_from_entry <= -stop_pct:
                    gross = btc * c
                    fee = gross * fee_rate
                    total_fees += fee
                    usdt = gross - fee
                    btc = 0.0
                    holding = False
                    num_trades += 1
                    stopped_out += 1
                    losses_cut += 1  # stopped = loss cut
                    # equity tracking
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

                # Sentiment filter (e.g. Fear & Greed < threshold)
                if filters_pass and sentiment_arr is not None:
                    sv = sentiment_arr[i]
                    if not np.isnan(sv) and sv >= sentiment_max:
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

        final_eq = equity_curve[-1] if equity_curve else capital
        total_ret = (final_eq - capital) / capital * 100
        wr = (wins / num_trades * 100) if num_trades > 0 else 0.0

        results.append(StopLossResult(
            stop_pct=stop_pct,
            total_trades=num_trades,
            stopped_out=stopped_out,
            wins_killed=wins_killed,
            losses_cut=losses_cut,
            avg_stopped_loss=-stop_pct,
            final_equity=round(final_eq, 2),
            total_return_pct=round(total_ret, 2),
            max_drawdown_pct=round(max_dd, 1),
            win_rate=round(wr, 1),
        ))

    return results


@dataclass
class AtrStopResult:
    """Result of applying an ATR-based stop loss to the strategy."""

    atr_multiplier: float
    total_trades: int
    stopped_out: int
    wins_killed: int
    losses_cut: int
    final_equity: float
    total_return_pct: float
    max_drawdown_pct: float
    win_rate: float
    avg_stop_pct: float  # average stop distance as % of price


def test_atr_stops(
    timestamps_5m: np.ndarray,
    closes_5m: np.ndarray,
    lows_5m: np.ndarray,
    highs_5m: np.ndarray,
    gate_signal: np.ndarray,
    tf_indicators: dict[str, np.ndarray],
    tf_data: TFData,
    filters: list[tuple[str, str, float]],
    atr_multipliers: list[float],
    fast_period: int = 9,
    slow_period: int = 21,
    fine_tf_minutes: int = 720,
    capital: float = 1200.0,
    warmup_bars: int = 0,
    fee_rate: float = 0.001,
) -> list[AtrStopResult]:
    """Test multiple ATR-based stop loss levels on the filtered hybrid strategy.

    Stop distance = atr_multiplier × ATR(14) at the 12h period of entry.
    The stop adapts to each asset's volatility at the time of entry.
    """
    results = []

    # Pre-compute shared signals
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

    n = len(timestamps_5m)
    bar_daily_key = [None] * n
    for key, indices in daily_groups.items():
        for idx in indices:
            bar_daily_key[idx] = key

    bar_fine_key: list[str | None] = [None] * n
    for key, indices in fine_groups.items():
        for idx in indices:
            bar_fine_key[idx] = key

    # ATR array from tf_indicators (12h level)
    atr_arr = tf_indicators.get("atr")

    for atr_mult in atr_multipliers:
        usdt = capital
        btc = 0.0
        holding = False
        entry_price = 0.0
        stop_price = 0.0
        total_fees = 0.0
        num_trades = 0
        wins = 0
        stopped_out = 0
        wins_killed = 0
        losses_cut = 0

        equity_curve: list[float] = []
        peak_equity = capital
        max_dd = 0.0

        daily_bullish = False
        fine_bullish = False
        current_daily: str | None = None
        current_fine: str | None = None

        stop_pcts_used: list[float] = []  # track actual stop distances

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

            # ATR stop check
            if holding and c <= stop_price:
                gross = btc * c
                fee = gross * fee_rate
                total_fees += fee
                usdt = gross - fee
                btc = 0.0
                holding = False
                num_trades += 1
                stopped_out += 1
                losses_cut += 1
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
                    # Get ATR at entry for stop calculation
                    entry_atr = 0.0
                    if atr_arr is not None and check_idx >= 0 and check_idx < len(atr_arr):
                        entry_atr = float(atr_arr[check_idx])
                        if np.isnan(entry_atr):
                            entry_atr = 0.0

                    fee = usdt * fee_rate
                    total_fees += fee
                    btc = (usdt - fee) / c
                    usdt = 0.0
                    holding = True
                    entry_price = c

                    # Set ATR-based stop
                    if entry_atr > 0:
                        stop_price = c - (atr_mult * entry_atr)
                        stop_pct = (atr_mult * entry_atr) / c * 100
                        stop_pcts_used.append(stop_pct)
                    else:
                        stop_price = 0.0  # no stop if ATR unavailable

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

        final_eq = equity_curve[-1] if equity_curve else capital
        total_ret = (final_eq - capital) / capital * 100
        wr = (wins / num_trades * 100) if num_trades > 0 else 0.0
        avg_stop = float(np.mean(stop_pcts_used)) if stop_pcts_used else 0.0

        results.append(AtrStopResult(
            atr_multiplier=atr_mult,
            total_trades=num_trades,
            stopped_out=stopped_out,
            wins_killed=wins_killed,
            losses_cut=losses_cut,
            final_equity=round(final_eq, 2),
            total_return_pct=round(total_ret, 2),
            max_drawdown_pct=round(max_dd, 1),
            win_rate=round(wr, 1),
            avg_stop_pct=round(avg_stop, 2),
        ))

    return results

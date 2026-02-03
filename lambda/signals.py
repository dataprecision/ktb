"""Pure signal computation — zero exchange/AWS dependencies.

All indicators computed with numpy only (no TA-Lib).
Implements the 5-layer signal-gated momentum strategy:
  Layer 1: BTC macro gate — 90d avg(ema_spread) > -0.002 on BTC daily
  Layer 2: Hybrid EMA 9/21 (daily + 12h both bullish)
  Layer 3: BB position > 0.85 (12h)
  Layer 4: Stop loss — BTC: fixed 4%, ETH: fixed 7% (exchange-native)
  Layer 5: Time exit — close if <+1% after 5 days (10 bars on 12h)
"""

from __future__ import annotations

import numpy as np


# ---------------------------------------------------------------------------
# Indicator computation (pure numpy, no TA-Lib)
# ---------------------------------------------------------------------------

def compute_ema(closes: np.ndarray, period: int) -> np.ndarray:
    """Exponential moving average matching TA-Lib's EMA output.

    Uses the standard recursive formula:
        EMA[0..period-2] = NaN
        EMA[period-1]    = SMA of first `period` values
        EMA[i]           = close[i] * k + EMA[i-1] * (1-k)   for i >= period
    """
    n = len(closes)
    ema = np.full(n, np.nan)
    if n < period:
        return ema

    k = 2.0 / (period + 1)

    # Seed with SMA
    ema[period - 1] = np.mean(closes[:period])

    for i in range(period, n):
        ema[i] = closes[i] * k + ema[i - 1] * (1.0 - k)

    return ema


def compute_bb(
    closes: np.ndarray,
    period: int = 20,
    std_mult: float = 2.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Bollinger Bands — returns (upper, middle, lower).

    middle = SMA(period)
    upper  = middle + std_mult * rolling_std
    lower  = middle - std_mult * rolling_std
    """
    n = len(closes)
    upper = np.full(n, np.nan)
    middle = np.full(n, np.nan)
    lower = np.full(n, np.nan)

    for i in range(period - 1, n):
        window = closes[i - period + 1 : i + 1]
        sma = np.mean(window)
        std = np.std(window, ddof=0)  # population std, matches TA-Lib
        middle[i] = sma
        upper[i] = sma + std_mult * std
        lower[i] = sma - std_mult * std

    return upper, middle, lower


def compute_bb_position(close: float, bb_upper: float, bb_lower: float) -> float:
    """Where price sits within Bollinger Bands — 0.0 (lower) to 1.0 (upper).

    Values > 1.0 mean price is above the upper band.
    Values < 0.0 mean price is below the lower band.
    """
    band_width = bb_upper - bb_lower
    if band_width <= 0:
        return 0.5
    return (close - bb_lower) / band_width


# ---------------------------------------------------------------------------
# Gate signal (Layer 1)
# ---------------------------------------------------------------------------

def compute_gate(btc_daily_closes: np.ndarray, threshold: float = -0.002) -> bool:
    """BTC macro gate — Layer 1.

    Computes 90-day average of (EMA9 - EMA21) / EMA21 on BTC daily closes.
    Gate is ON when this spread > threshold.
    """
    ema9 = compute_ema(btc_daily_closes, 9)
    ema21 = compute_ema(btc_daily_closes, 21)

    # Need at least 90 valid ema_spread values
    spread = np.where(
        (~np.isnan(ema9)) & (~np.isnan(ema21)) & (ema21 != 0),
        (ema9 - ema21) / ema21,
        np.nan,
    )

    # Use last 90 daily values
    valid_spread = spread[~np.isnan(spread)]
    if len(valid_spread) < 90:
        return False

    avg_spread = np.mean(valid_spread[-90:])
    return float(avg_spread) > threshold


# ---------------------------------------------------------------------------
# Entry signal (Layers 2 + 3)
# ---------------------------------------------------------------------------

def compute_entry_signal(
    closes_12h: np.ndarray,
    daily_closes: np.ndarray,
    gate_on: bool,
) -> bool:
    """Entry signal — Layers 2 + 3.

    Layer 2: daily EMA9 > EMA21 AND 12h EMA9 > EMA21 (both bullish)
    Layer 3: BB position > 0.85 on 12h timeframe

    Returns True if all conditions met.
    """
    if not gate_on:
        return False

    # Daily EMA check
    daily_ema9 = compute_ema(daily_closes, 9)
    daily_ema21 = compute_ema(daily_closes, 21)

    if np.isnan(daily_ema9[-1]) or np.isnan(daily_ema21[-1]):
        return False
    if daily_ema9[-1] <= daily_ema21[-1]:
        return False

    # 12h EMA check
    ema9_12h = compute_ema(closes_12h, 9)
    ema21_12h = compute_ema(closes_12h, 21)

    if np.isnan(ema9_12h[-1]) or np.isnan(ema21_12h[-1]):
        return False
    if ema9_12h[-1] <= ema21_12h[-1]:
        return False

    # BB position check on 12h
    bb_upper, bb_middle, bb_lower = compute_bb(closes_12h, period=20, std_mult=2.0)
    if np.isnan(bb_upper[-1]) or np.isnan(bb_lower[-1]):
        return False

    bb_pos = compute_bb_position(closes_12h[-1], bb_upper[-1], bb_lower[-1])
    if bb_pos <= 0.85:
        return False

    return True


# ---------------------------------------------------------------------------
# Exit signal (Layer 2 reversal)
# ---------------------------------------------------------------------------

def compute_exit_signal(
    closes_12h: np.ndarray,
    daily_closes: np.ndarray,
) -> bool:
    """Signal-based exit — EMA bearish on either timeframe.

    Exit when: daily EMA9 < EMA21  OR  12h EMA9 < EMA21
    """
    # Daily EMA check
    daily_ema9 = compute_ema(daily_closes, 9)
    daily_ema21 = compute_ema(daily_closes, 21)

    if not np.isnan(daily_ema9[-1]) and not np.isnan(daily_ema21[-1]):
        if daily_ema9[-1] < daily_ema21[-1]:
            return True

    # 12h EMA check
    ema9_12h = compute_ema(closes_12h, 9)
    ema21_12h = compute_ema(closes_12h, 21)

    if not np.isnan(ema9_12h[-1]) and not np.isnan(ema21_12h[-1]):
        if ema9_12h[-1] < ema21_12h[-1]:
            return True

    return False


# ---------------------------------------------------------------------------
# Time exit (Layer 5)
# ---------------------------------------------------------------------------

def should_time_exit(
    entry_price: float,
    current_price: float,
    bars_held: int,
    min_bars: int = 10,
    min_return_pct: float = 1.0,
) -> bool:
    """Time exit — Layer 5.

    Close if position held >= min_bars (10 bars = 5 days on 12h)
    and return is < min_return_pct%.
    """
    if bars_held < min_bars:
        return False

    pct_return = ((current_price - entry_price) / entry_price) * 100.0
    return pct_return < min_return_pct


# ---------------------------------------------------------------------------
# Stop-loss prices (Layer 4)
# ---------------------------------------------------------------------------

STOP_PCT = {
    "BTC": 5.0,
    "ETH": 7.0,
}

STOP_LIMIT_OFFSET_PCT = 0.2  # limit price 0.2% below stop to ensure fill


def compute_stop_price(coin: str, entry_price: float) -> float:
    """Compute stop-loss trigger price for a coin."""
    pct = STOP_PCT.get(coin, 5.0)
    return entry_price * (1.0 - pct / 100.0)


def compute_stop_limit_price(coin: str, entry_price: float) -> float:
    """Compute stop-limit sell price (slightly below stop trigger)."""
    stop = compute_stop_price(coin, entry_price)
    return stop * (1.0 - STOP_LIMIT_OFFSET_PCT / 100.0)


# ---------------------------------------------------------------------------
# Allocation
# ---------------------------------------------------------------------------

ALLOCATION_USDT = {
    "BTC": 1400.0,
    "ETH": 1400.0,
}

SYMBOLS = {
    "BTC": "BTC/USDT",
    "ETH": "ETH/USDT",
}

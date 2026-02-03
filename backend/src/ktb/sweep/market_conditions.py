"""Market condition analyzer — labels time periods by return, volatility, and trend.

Used to segment sweep results so we can find which grid params work best
in which market conditions.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ktb.indicators.engine import IndicatorResult

# Thresholds for labeling
BULL_THRESHOLD = 5.0  # >5% return = bull
BEAR_THRESHOLD = -5.0  # <-5% return = bear
HIGH_VOL_THRESHOLD = 0.02  # ATR/price > 2% = high vol
ADX_TREND_THRESHOLD = 25.0  # ADX > 25 = trending


@dataclass
class MarketCondition:
    """Market condition labels for a time period."""

    avg_return_pct: float
    avg_volatility: float  # mean(ATR/price)
    avg_adx: float
    return_label: str  # "bull" / "bear" / "flat"
    vol_label: str  # "high_vol" / "low_vol"
    trend_label: str  # "trending" / "ranging"
    market_label: str  # Combined: "bull_high_vol_trending"


def analyze_period(
    closes: np.ndarray,
    indicators: IndicatorResult,
    start_idx: int,
    end_idx: int,
) -> MarketCondition:
    """Analyze market conditions for a slice of data.

    Args:
        closes: Full close price array
        indicators: Pre-computed indicators on the full array
        start_idx: Start index (inclusive)
        end_idx: End index (exclusive)

    Returns:
        MarketCondition with labels and averages
    """
    period_closes = closes[start_idx:end_idx]
    period_atr = indicators.atr[start_idx:end_idx]
    period_adx = indicators.adx[start_idx:end_idx]

    # Return over the period
    if len(period_closes) >= 2 and period_closes[0] > 0:
        period_return_pct = ((period_closes[-1] - period_closes[0]) / period_closes[0]) * 100
    else:
        period_return_pct = 0.0

    # Average volatility: ATR / price ratio
    valid_atr = ~np.isnan(period_atr)
    valid_prices = period_closes > 0
    valid_mask = valid_atr & valid_prices
    if np.any(valid_mask):
        avg_volatility = float(np.mean(period_atr[valid_mask] / period_closes[valid_mask]))
    else:
        avg_volatility = 0.0

    # Average ADX
    valid_adx = period_adx[~np.isnan(period_adx)]
    avg_adx = float(np.mean(valid_adx)) if len(valid_adx) > 0 else 0.0

    # Labels
    if period_return_pct > BULL_THRESHOLD:
        return_label = "bull"
    elif period_return_pct < BEAR_THRESHOLD:
        return_label = "bear"
    else:
        return_label = "flat"

    vol_label = "high_vol" if avg_volatility > HIGH_VOL_THRESHOLD else "low_vol"
    trend_label = "trending" if avg_adx > ADX_TREND_THRESHOLD else "ranging"
    market_label = f"{return_label}_{vol_label}_{trend_label}"

    return MarketCondition(
        avg_return_pct=round(period_return_pct, 2),
        avg_volatility=round(avg_volatility, 6),
        avg_adx=round(avg_adx, 1),
        return_label=return_label,
        vol_label=vol_label,
        trend_label=trend_label,
        market_label=market_label,
    )

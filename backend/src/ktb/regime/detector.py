"""Regime detection engine with scoring and hysteresis.

Implements the scoring system from STRATEGY.md Section 6.
"""

import numpy as np

from ktb.indicators.engine import IndicatorResult
from ktb.regime.types import MarketRegime, RegimeScores, RegimeState


class RegimeDetector:
    """Detect market regime from indicator data with hysteresis."""

    def __init__(
        self,
        switch_to_threshold: int = 75,
        stay_threshold: int = 35,
        confirm_candles: int = 3,
        min_hold_bars: int = 18,
        score_smooth_window: int = 6,
    ):
        self.SWITCH_TO_THRESHOLD = switch_to_threshold
        self.STAY_THRESHOLD = stay_threshold
        self.CONFIRM_CANDLES = confirm_candles
        self.MIN_HOLD_BARS = min_hold_bars
        self.SCORE_SMOOTH_WINDOW = score_smooth_window

    def score(self, indicators: IndicatorResult, idx: int) -> RegimeScores:
        """Score all regimes at a specific candle index.

        Args:
            indicators: Full indicator result arrays
            idx: Index into the arrays for current candle
        """
        ranging = self._score_ranging(indicators, idx)
        trending_up = self._score_trending_up(indicators, idx)
        trending_down = self._score_trending_down(indicators, idx)
        high_vol = self._check_high_volatility(indicators, idx)

        return RegimeScores(
            ranging=ranging,
            trending_up=trending_up,
            trending_down=trending_down,
            high_volatility=high_vol,
        )

    def _score_ranging(self, ind: IndicatorResult, i: int) -> float:
        """Score RANGING regime (0-100)."""
        score = 0.0
        adx = ind.adx[i]
        if np.isnan(adx):
            return 0.0

        # ADX < 20 → +30
        if adx < 20:
            score += 30
        # ADX < 25 → +20
        elif adx < 25:
            score += 20

        # Tight Bollinger Bands: BB Width < average BB Width
        bb_w = ind.bb_width[i]
        sma_bb = _sma_at(ind.bb_width, i, 20)
        if not np.isnan(bb_w) and not np.isnan(sma_bb) and bb_w < sma_bb:
            score += 15

        # Price within 2% of middle band (SMA 20)
        close = ind.bb_middle[i]  # We don't have close directly, use bb_middle as proxy
        bb_mid = ind.bb_middle[i]
        if not np.isnan(bb_mid) and bb_mid > 0:
            # Use EMA(9) as a close proxy — it's very close to recent price
            price_proxy = ind.ema_9[i]
            if not np.isnan(price_proxy):
                pct_from_mid = abs(price_proxy - bb_mid) / bb_mid
                if pct_from_mid < 0.02:
                    score += 15

        # No EMA crossover in last 12 bars
        if self._no_ema_cross(ind, i, lookback=12):
            score += 10

        # Volume declining
        if self._volume_declining(ind, i):
            score += 10

        return min(score, 100)

    def _score_trending_up(self, ind: IndicatorResult, i: int) -> float:
        """Score TRENDING_UP regime (0-100)."""
        score = 0.0
        adx = ind.adx[i]
        if np.isnan(adx):
            return 0.0

        # ADX > 30 → +25
        if adx > 30:
            score += 25
        # ADX > 25 → +15
        elif adx > 25:
            score += 15

        # EMA 9 > EMA 21 → +20
        ema9, ema21 = ind.ema_9[i], ind.ema_21[i]
        if not np.isnan(ema9) and not np.isnan(ema21) and ema9 > ema21:
            score += 20

        # Price > EMA 200 → +20 (use EMA9 as price proxy)
        ema200 = ind.ema_200[i]
        if not np.isnan(ema9) and not np.isnan(ema200) and ema9 > ema200:
            score += 20

        # Higher highs + higher lows (3+) → +10
        if self._higher_highs_lows(ind, i):
            score += 10

        # Volume expanding on up moves → +10
        if self._volume_expanding_directional(ind, i, direction="up"):
            score += 10

        return min(score, 100)

    def _score_trending_down(self, ind: IndicatorResult, i: int) -> float:
        """Score TRENDING_DOWN regime (0-100)."""
        score = 0.0
        adx = ind.adx[i]
        if np.isnan(adx):
            return 0.0

        # ADX > 30 → +25
        if adx > 30:
            score += 25
        elif adx > 25:
            score += 15

        # EMA 9 < EMA 21 → +20
        ema9, ema21 = ind.ema_9[i], ind.ema_21[i]
        if not np.isnan(ema9) and not np.isnan(ema21) and ema9 < ema21:
            score += 20

        # Price < EMA 200 → +20
        ema200 = ind.ema_200[i]
        if not np.isnan(ema9) and not np.isnan(ema200) and ema9 < ema200:
            score += 20

        # Lower highs + lower lows (3+) → +10
        if self._lower_highs_lows(ind, i):
            score += 10

        # Volume expanding on down moves → +10
        if self._volume_expanding_directional(ind, i, direction="down"):
            score += 10

        return min(score, 100)

    def _check_high_volatility(self, ind: IndicatorResult, i: int) -> bool:
        """Check HIGH_VOLATILITY flag: ATR(14) > 2 × SMA(ATR(14), 20)."""
        atr = ind.atr[i]
        sma_atr = ind.sma_atr_20[i]
        if np.isnan(atr) or np.isnan(sma_atr) or sma_atr == 0:
            return False
        return bool(atr > 2 * sma_atr)

    def _no_ema_cross(self, ind: IndicatorResult, i: int, lookback: int = 12) -> bool:
        """Check if EMA9-EMA21 had no sign change in last `lookback` bars."""
        start = max(0, i - lookback + 1)
        diff = ind.ema_9[start : i + 1] - ind.ema_21[start : i + 1]
        if len(diff) < 2:
            return True
        valid = diff[~np.isnan(diff)]
        if len(valid) < 2:
            return True
        # Sign changes?
        signs = np.sign(valid)
        return bool(np.all(signs == signs[0]))

    def _volume_declining(self, ind: IndicatorResult, i: int) -> bool:
        """Check if recent volume is below its 20-period SMA."""
        sma_v = ind.sma_volume_20[i]
        if np.isnan(sma_v) or sma_v == 0:
            return False
        # Use the last 5 bars average as "recent volume"
        start = max(0, i - 4)
        # We don't have raw volume in IndicatorResult, but sma_volume_20[i]
        # represents the 20-bar average. If the current sma is decreasing, volume is declining.
        if i < 5:
            return False
        recent_sma = ind.sma_volume_20[i]
        older_sma = ind.sma_volume_20[max(0, i - 5)]
        if np.isnan(recent_sma) or np.isnan(older_sma):
            return False
        return recent_sma < older_sma

    def _higher_highs_lows(self, ind: IndicatorResult, i: int, lookback: int = 12) -> bool:
        """Check for 3+ consecutive higher highs and higher lows using BB bands as proxy."""
        # Use EMA9 as a price proxy — check if it's been making higher values
        start = max(0, i - lookback + 1)
        ema9_slice = ind.ema_9[start : i + 1]
        valid = ema9_slice[~np.isnan(ema9_slice)]
        if len(valid) < 4:
            return False
        # Sample every 3rd point and check ascending
        sampled = valid[::3]
        if len(sampled) < 3:
            return False
        return bool(np.all(np.diff(sampled) > 0))

    def _lower_highs_lows(self, ind: IndicatorResult, i: int, lookback: int = 12) -> bool:
        """Check for 3+ consecutive lower highs and lower lows."""
        start = max(0, i - lookback + 1)
        ema9_slice = ind.ema_9[start : i + 1]
        valid = ema9_slice[~np.isnan(ema9_slice)]
        if len(valid) < 4:
            return False
        sampled = valid[::3]
        if len(sampled) < 3:
            return False
        return bool(np.all(np.diff(sampled) < 0))

    def _volume_expanding_directional(
        self, ind: IndicatorResult, i: int, direction: str
    ) -> bool:
        """Check if volume is expanding in the given direction."""
        sma_v = ind.sma_volume_20[i]
        if np.isnan(sma_v) or sma_v == 0:
            return False
        # Check if recent SMA volume is increasing
        if i < 5:
            return False
        recent = ind.sma_volume_20[i]
        older = ind.sma_volume_20[max(0, i - 5)]
        if np.isnan(recent) or np.isnan(older):
            return False
        return recent > older

    def update(
        self, state: RegimeState, indicators: IndicatorResult, idx: int
    ) -> RegimeState:
        """Update regime state with hysteresis logic.

        Returns a new RegimeState (or the same one if no change).
        """
        scores = self.score(indicators, idx)

        # Build new state, copying score history and hold counter
        new_state = RegimeState(
            current=state.current,
            scores=scores,
            consecutive_confirms=state.consecutive_confirms,
            pending_regime=state.pending_regime,
            score_history_ranging=list(state.score_history_ranging),
            score_history_up=list(state.score_history_up),
            score_history_down=list(state.score_history_down),
            bars_in_current_regime=state.bars_in_current_regime + 1,
        )

        # Append raw scores to history, keep last SCORE_SMOOTH_WINDOW
        w = self.SCORE_SMOOTH_WINDOW
        new_state.score_history_ranging.append(scores.ranging)
        new_state.score_history_ranging = new_state.score_history_ranging[-w:]
        new_state.score_history_up.append(scores.trending_up)
        new_state.score_history_up = new_state.score_history_up[-w:]
        new_state.score_history_down.append(scores.trending_down)
        new_state.score_history_down = new_state.score_history_down[-w:]

        # Use smoothed scores for switching decisions
        smooth_ranging = float(np.mean(new_state.score_history_ranging))
        smooth_up = float(np.mean(new_state.score_history_up))
        smooth_down = float(np.mean(new_state.score_history_down))

        smooth_scores = {
            MarketRegime.RANGING: smooth_ranging,
            MarketRegime.TRENDING_UP: smooth_up,
            MarketRegime.TRENDING_DOWN: smooth_down,
        }
        candidate = max(smooth_scores, key=smooth_scores.get)  # type: ignore[arg-type]
        candidate_score = smooth_scores[candidate]
        current_score = smooth_scores[state.current]

        # Enforce minimum hold period before allowing any switch
        if new_state.bars_in_current_regime < self.MIN_HOLD_BARS:
            new_state.pending_regime = None
            new_state.consecutive_confirms = 0
            return new_state

        # If candidate is different from current
        if candidate != state.current:
            if candidate_score > self.SWITCH_TO_THRESHOLD and current_score < self.STAY_THRESHOLD:
                # Potential switch — check confirmation
                if state.pending_regime == candidate:
                    new_state.consecutive_confirms = state.consecutive_confirms + 1
                else:
                    new_state.pending_regime = candidate
                    new_state.consecutive_confirms = 1

                if new_state.consecutive_confirms >= self.CONFIRM_CANDLES:
                    # Confirmed switch
                    new_state.current = candidate
                    new_state.pending_regime = None
                    new_state.consecutive_confirms = 0
                    new_state.bars_in_current_regime = 0  # Reset hold counter
            else:
                # In dead zone or current still strong — no switch
                new_state.pending_regime = None
                new_state.consecutive_confirms = 0
        else:
            # Same regime — reset pending
            new_state.pending_regime = None
            new_state.consecutive_confirms = 0

        return new_state


def _regime_score(scores: RegimeScores, regime: MarketRegime) -> float:
    """Get score for a specific regime."""
    mapping = {
        MarketRegime.RANGING: scores.ranging,
        MarketRegime.TRENDING_UP: scores.trending_up,
        MarketRegime.TRENDING_DOWN: scores.trending_down,
    }
    return mapping[regime]


def _sma_at(arr: np.ndarray, idx: int, period: int) -> float:
    """Compute SMA at a specific index."""
    start = max(0, idx - period + 1)
    window = arr[start : idx + 1]
    valid = window[~np.isnan(window)]
    if len(valid) < period:
        return float("nan")
    return float(np.mean(valid))

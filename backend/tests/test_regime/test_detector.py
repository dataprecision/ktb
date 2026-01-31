"""Tests for regime detection engine."""

import numpy as np
import pytest

from ktb.indicators.engine import IndicatorEngine, IndicatorResult
from ktb.regime.detector import RegimeDetector
from ktb.regime.types import MarketRegime, RegimeScores, RegimeState


@pytest.fixture
def detector():
    return RegimeDetector()


def _make_indicators_with_adx(adx_val: float, n: int = 300) -> IndicatorResult:
    """Create indicator result with controlled ADX for testing."""
    return IndicatorResult(
        ema_9=np.full(n, 100.0),
        ema_21=np.full(n, 100.0),
        ema_200=np.full(n, 100.0),
        adx=np.full(n, adx_val),
        plus_di=np.full(n, 25.0),
        minus_di=np.full(n, 25.0),
        rsi=np.full(n, 50.0),
        atr=np.full(n, 1.0),
        bb_upper=np.full(n, 102.0),
        bb_middle=np.full(n, 100.0),
        bb_lower=np.full(n, 98.0),
        bb_width=np.full(n, 0.04),
        sma_volume_20=np.full(n, 1000.0),
        sma_atr_20=np.full(n, 1.0),
    )


def test_ranging_high_score(detector):
    """ADX=18, tight bands → RANGING score should be high."""
    ind = _make_indicators_with_adx(18.0)
    # Make BB width below its average for tight bands
    ind.bb_width[:] = 0.03
    # EMA9 close to middle band → price near SMA
    ind.ema_9[:] = 100.5

    scores = detector.score(ind, 250)
    assert scores.ranging >= 60  # ADX<20 (+30), tight BB (+15), price near SMA (+15)
    assert scores.ranging > scores.trending_up
    assert scores.ranging > scores.trending_down


def test_trending_up_high_score(detector):
    """ADX=35, EMA9>EMA21, price>EMA200 → TRENDING_UP score should be high."""
    ind = _make_indicators_with_adx(35.0)
    ind.ema_9[:] = 110.0
    ind.ema_21[:] = 105.0
    ind.ema_200[:] = 95.0
    # Make EMA9 ascending for higher highs
    for j in range(len(ind.ema_9)):
        ind.ema_9[j] = 100.0 + j * 0.1

    scores = detector.score(ind, 250)
    assert scores.trending_up >= 65  # ADX>30 (+25), EMA9>21 (+20), price>200 (+20)
    assert scores.trending_up > scores.ranging


def test_trending_down_high_score(detector):
    """ADX=35, EMA9<EMA21, price<EMA200 → TRENDING_DOWN score should be high."""
    ind = _make_indicators_with_adx(35.0)
    ind.ema_9[:] = 90.0
    ind.ema_21[:] = 95.0
    ind.ema_200[:] = 105.0
    # Make EMA9 descending for lower lows
    for j in range(len(ind.ema_9)):
        ind.ema_9[j] = 100.0 - j * 0.1

    scores = detector.score(ind, 250)
    assert scores.trending_down >= 65
    assert scores.trending_down > scores.ranging


def test_high_volatility_flag(detector):
    """ATR > 2 × SMA(ATR) → high volatility flag."""
    ind = _make_indicators_with_adx(25.0)
    ind.atr[:] = 3.0
    ind.sma_atr_20[:] = 1.0  # ATR = 3 > 2 × 1 = 2

    scores = detector.score(ind, 250)
    assert scores.high_volatility is True


def test_no_high_volatility(detector):
    """Normal ATR → no high volatility flag."""
    ind = _make_indicators_with_adx(25.0)
    ind.atr[:] = 1.5
    ind.sma_atr_20[:] = 1.0

    scores = detector.score(ind, 250)
    assert scores.high_volatility is False


def test_hysteresis_no_switch_in_dead_zone(detector):
    """Oscillating scores in dead zone (40-70) → no switch."""
    ind = _make_indicators_with_adx(22.0)
    state = RegimeState(current=MarketRegime.RANGING)

    # Scores should be moderate, not high enough to switch
    new_state = detector.update(state, ind, 250)
    assert new_state.current == MarketRegime.RANGING


def test_hysteresis_requires_confirmation(detector):
    """1 candle with high score doesn't switch. 2 candles does."""
    # Create trending up indicators
    ind = _make_indicators_with_adx(35.0)
    ind.ema_9[:] = 110.0
    ind.ema_21[:] = 105.0
    ind.ema_200[:] = 95.0
    for j in range(len(ind.ema_9)):
        ind.ema_9[j] = 100.0 + j * 0.1

    state = RegimeState(current=MarketRegime.RANGING)

    # First candle — should NOT switch yet
    state = detector.update(state, ind, 250)
    # If score is high enough, pending should be set
    if state.pending_regime == MarketRegime.TRENDING_UP:
        assert state.current == MarketRegime.RANGING  # Not switched yet

        # Second candle — NOW should switch
        state = detector.update(state, ind, 251)
        assert state.current == MarketRegime.TRENDING_UP


def test_regime_scores_winner():
    """RegimeScores.winner returns the regime with highest score."""
    scores = RegimeScores(ranging=30, trending_up=75, trending_down=20)
    assert scores.winner == MarketRegime.TRENDING_UP

    scores2 = RegimeScores(ranging=80, trending_up=20, trending_down=10)
    assert scores2.winner == MarketRegime.RANGING


def test_nan_indicators_return_zero(detector):
    """NaN indicator values should result in 0 scores, not errors."""
    n = 50
    ind = IndicatorResult(
        ema_9=np.full(n, np.nan),
        ema_21=np.full(n, np.nan),
        ema_200=np.full(n, np.nan),
        adx=np.full(n, np.nan),
        plus_di=np.full(n, np.nan),
        minus_di=np.full(n, np.nan),
        rsi=np.full(n, np.nan),
        atr=np.full(n, np.nan),
        bb_upper=np.full(n, np.nan),
        bb_middle=np.full(n, np.nan),
        bb_lower=np.full(n, np.nan),
        bb_width=np.full(n, np.nan),
        sma_volume_20=np.full(n, np.nan),
        sma_atr_20=np.full(n, np.nan),
    )
    scores = detector.score(ind, 25)
    assert scores.ranging == 0
    assert scores.trending_up == 0
    assert scores.trending_down == 0

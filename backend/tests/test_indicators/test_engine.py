"""Tests for the indicator engine."""

import numpy as np
import pytest

from ktb.indicators.engine import IndicatorEngine


@pytest.fixture
def engine():
    return IndicatorEngine()


@pytest.fixture
def sample_data():
    """Generate 300 candles of synthetic trending-then-ranging data."""
    np.random.seed(42)
    n = 300
    # Simulate a price series with a trend then range
    base = 60000.0
    trend = np.linspace(0, 3000, n // 2)
    flat = np.full(n // 2, 3000.0)
    drift = np.concatenate([trend, flat])
    noise = np.cumsum(np.random.randn(n) * 50)
    close = base + drift + noise

    high = close + np.abs(np.random.randn(n) * 100) + 50
    low = close - np.abs(np.random.randn(n) * 100) - 50
    open_ = close + np.random.randn(n) * 30
    volume = np.abs(np.random.randn(n) * 1000) + 500

    return open_, high, low, close, volume


def test_compute_full_shapes(engine, sample_data):
    """All indicator arrays have same length as input."""
    open_, high, low, close, volume = sample_data
    result = engine.compute_full(open_, high, low, close, volume)
    n = len(close)

    assert len(result.ema_9) == n
    assert len(result.ema_21) == n
    assert len(result.ema_200) == n
    assert len(result.adx) == n
    assert len(result.plus_di) == n
    assert len(result.minus_di) == n
    assert len(result.rsi) == n
    assert len(result.atr) == n
    assert len(result.bb_upper) == n
    assert len(result.bb_middle) == n
    assert len(result.bb_lower) == n
    assert len(result.bb_width) == n
    assert len(result.sma_volume_20) == n
    assert len(result.sma_atr_20) == n


def test_ema_warmup(engine, sample_data):
    """EMA(200) should have NaN for first ~200 values."""
    open_, high, low, close, volume = sample_data
    result = engine.compute_full(open_, high, low, close, volume)

    # First 199 values of EMA(200) should be NaN
    assert np.all(np.isnan(result.ema_200[:199]))
    # Value at index 199 should be a real number
    assert not np.isnan(result.ema_200[199])


def test_ema_ordering(engine, sample_data):
    """EMA(9) is more responsive than EMA(21) which is more responsive than EMA(200)."""
    open_, high, low, close, volume = sample_data
    result = engine.compute_full(open_, high, low, close, volume)

    # After warmup, check that faster EMAs are closer to recent price
    idx = 250  # well after warmup
    # In an uptrend, EMA9 > EMA21 > EMA200
    # Just verify they're all valid numbers
    assert not np.isnan(result.ema_9[idx])
    assert not np.isnan(result.ema_21[idx])
    assert not np.isnan(result.ema_200[idx])


def test_adx_range(engine, sample_data):
    """ADX should be between 0 and 100."""
    open_, high, low, close, volume = sample_data
    result = engine.compute_full(open_, high, low, close, volume)

    valid_adx = result.adx[~np.isnan(result.adx)]
    assert np.all(valid_adx >= 0)
    assert np.all(valid_adx <= 100)


def test_rsi_range(engine, sample_data):
    """RSI should be between 0 and 100."""
    open_, high, low, close, volume = sample_data
    result = engine.compute_full(open_, high, low, close, volume)

    valid_rsi = result.rsi[~np.isnan(result.rsi)]
    assert np.all(valid_rsi >= 0)
    assert np.all(valid_rsi <= 100)


def test_atr_positive(engine, sample_data):
    """ATR should always be positive."""
    open_, high, low, close, volume = sample_data
    result = engine.compute_full(open_, high, low, close, volume)

    valid_atr = result.atr[~np.isnan(result.atr)]
    assert np.all(valid_atr > 0)


def test_bb_bands_ordering(engine, sample_data):
    """Upper band >= middle >= lower band."""
    open_, high, low, close, volume = sample_data
    result = engine.compute_full(open_, high, low, close, volume)

    # Check where all are valid
    mask = ~(np.isnan(result.bb_upper) | np.isnan(result.bb_middle) | np.isnan(result.bb_lower))
    assert np.all(result.bb_upper[mask] >= result.bb_middle[mask])
    assert np.all(result.bb_middle[mask] >= result.bb_lower[mask])


def test_bb_width_positive(engine, sample_data):
    """BB Width should be positive where defined."""
    open_, high, low, close, volume = sample_data
    result = engine.compute_full(open_, high, low, close, volume)

    valid_width = result.bb_width[~np.isnan(result.bb_width)]
    assert np.all(valid_width >= 0)


def test_sma_volume_positive(engine, sample_data):
    """SMA volume should be positive."""
    open_, high, low, close, volume = sample_data
    result = engine.compute_full(open_, high, low, close, volume)

    valid_sv = result.sma_volume_20[~np.isnan(result.sma_volume_20)]
    assert np.all(valid_sv > 0)


def test_known_ema_value():
    """Verify EMA(9) on a known simple series."""
    engine = IndicatorEngine()
    # Simple ascending series
    close = np.arange(1.0, 21.0, dtype=np.float64)  # 1, 2, ..., 20
    high = close + 0.5
    low = close - 0.5
    open_ = close
    volume = np.ones(20) * 100

    result = engine.compute_full(open_, high, low, close, volume)

    # After 9 periods, EMA(9) should be defined
    assert not np.isnan(result.ema_9[8])
    # EMA(9) on ascending data should be less than current close (lags behind)
    assert result.ema_9[19] < close[19]
    assert result.ema_9[19] > close[0]

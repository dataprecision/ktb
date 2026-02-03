"""Indicator engine — computes all technical indicators using TA-Lib.

Computes on entire arrays at once — O(n). Results are indexed by position,
safe for backtesting because TA-Lib indicators are causal (backward-looking only).
"""

from dataclasses import dataclass

import numpy as np
import talib


@dataclass
class IndicatorResult:
    """All computed indicators, stored as numpy arrays aligned to input candles.

    NaN values indicate insufficient warmup data for that indicator at that index.
    """

    # EMAs
    ema_9: np.ndarray
    ema_21: np.ndarray
    ema_200: np.ndarray

    # ADX and Directional Indicators
    adx: np.ndarray  # ADX(14)
    plus_di: np.ndarray  # +DI(14)
    minus_di: np.ndarray  # -DI(14)

    # RSI
    rsi: np.ndarray  # RSI(14)

    # ATR
    atr: np.ndarray  # ATR(14)

    # Bollinger Bands
    bb_upper: np.ndarray  # Upper band (20, 2)
    bb_middle: np.ndarray  # Middle band (SMA 20)
    bb_lower: np.ndarray  # Lower band (20, 2)
    bb_width: np.ndarray  # (upper - lower) / middle

    # Volume and ATR moving averages
    sma_volume_20: np.ndarray  # SMA of volume, period 20
    sma_atr_20: np.ndarray  # SMA of ATR(14), period 20

    # MACD
    macd: np.ndarray          # MACD line (EMA12 - EMA26)
    macd_signal: np.ndarray   # Signal line (EMA9 of MACD)
    macd_hist: np.ndarray     # Histogram (MACD - signal)

    # Stochastic Oscillator
    stoch_k: np.ndarray  # %K (14,3,3)
    stoch_d: np.ndarray  # %D (signal)

    # Rate of Change
    roc: np.ndarray  # ROC(10) — 10-period % change

    # On-Balance Volume
    obv: np.ndarray

    # VWAP (cumulative, resets daily for intraday — for daily data, rolling)
    vwap: np.ndarray


class IndicatorEngine:
    """Computes all required technical indicators on OHLCV data."""

    def compute_full(
        self,
        open: np.ndarray,
        high: np.ndarray,
        low: np.ndarray,
        close: np.ndarray,
        volume: np.ndarray,
    ) -> IndicatorResult:
        """Compute all indicators on the full price history.

        Args:
            open: Open prices array
            high: High prices array
            low: Low prices array
            close: Close prices array
            volume: Volume array

        Returns:
            IndicatorResult with all indicators as numpy arrays.
            Arrays are same length as input. NaN where insufficient warmup.
        """
        # EMAs
        ema_9 = talib.EMA(close, timeperiod=9)
        ema_21 = talib.EMA(close, timeperiod=21)
        ema_200 = talib.EMA(close, timeperiod=200)

        # ADX and Directional Indicators
        adx = talib.ADX(high, low, close, timeperiod=14)
        plus_di = talib.PLUS_DI(high, low, close, timeperiod=14)
        minus_di = talib.MINUS_DI(high, low, close, timeperiod=14)

        # RSI
        rsi = talib.RSI(close, timeperiod=14)

        # ATR
        atr = talib.ATR(high, low, close, timeperiod=14)

        # Bollinger Bands
        bb_upper, bb_middle, bb_lower = talib.BBANDS(
            close, timeperiod=20, nbdevup=2, nbdevdn=2, matype=0
        )

        # Derived: BB Width
        with np.errstate(divide="ignore", invalid="ignore"):
            bb_width = np.where(bb_middle != 0, (bb_upper - bb_lower) / bb_middle, np.nan)

        # SMA of Volume (20 period)
        sma_volume_20 = talib.SMA(volume, timeperiod=20)

        # SMA of ATR (20 period) — for high-volatility detection
        sma_atr_20 = talib.SMA(atr, timeperiod=20)

        # MACD (12, 26, 9)
        macd, macd_signal, macd_hist = talib.MACD(
            close, fastperiod=12, slowperiod=26, signalperiod=9
        )

        # Stochastic Oscillator (14, 3, 3)
        stoch_k, stoch_d = talib.STOCH(
            high, low, close,
            fastk_period=14, slowk_period=3, slowk_matype=0,
            slowd_period=3, slowd_matype=0,
        )

        # Rate of Change (10-period)
        roc = talib.ROC(close, timeperiod=10)

        # On-Balance Volume
        obv = talib.OBV(close, volume)

        # VWAP — rolling 20-period VWAP (cumulative for daily data)
        typical_price = (high + low + close) / 3.0
        cum_tp_vol = np.nancumsum(typical_price * volume)
        cum_vol = np.nancumsum(volume)
        with np.errstate(divide="ignore", invalid="ignore"):
            vwap = np.where(cum_vol > 0, cum_tp_vol / cum_vol, np.nan)

        return IndicatorResult(
            ema_9=ema_9,
            ema_21=ema_21,
            ema_200=ema_200,
            adx=adx,
            plus_di=plus_di,
            minus_di=minus_di,
            rsi=rsi,
            atr=atr,
            bb_upper=bb_upper,
            bb_middle=bb_middle,
            bb_lower=bb_lower,
            bb_width=bb_width,
            sma_volume_20=sma_volume_20,
            sma_atr_20=sma_atr_20,
            macd=macd,
            macd_signal=macd_signal,
            macd_hist=macd_hist,
            stoch_k=stoch_k,
            stoch_d=stoch_d,
            roc=roc,
            obv=obv,
            vwap=vwap,
        )

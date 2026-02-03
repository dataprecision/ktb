"""Perpetual Momentum Bot — SOL/USDT.

EMA(9) cross EMA(21), direction filter (EMA200), RSI 30-70,
volume filter, stop 1.5×ATR, trailing 2×ATR, 3x max leverage, 2% risk/trade.
"""

from datetime import datetime

import numpy as np

from ktb.exchange.interface import Fill, Order, OrderSide, OrderType
from ktb.indicators.engine import IndicatorResult
from ktb.strategies.base import BaseStrategy


class MomentumStrategy(BaseStrategy):
    """Perpetual futures momentum strategy."""

    name = "momentum"

    def __init__(
        self,
        symbol: str = "SOL/USDT",
        capital: float = 1200.0,
        max_leverage: int = 3,
        risk_per_trade_pct: float = 0.02,
        stop_atr_mult: float = 1.5,
        trail_atr_mult: float = 2.0,
        trail_activate_atr: float = 1.0,
        rsi_lower: int = 25,
        rsi_upper: int = 75,
        volume_mult: float = 0.8,
        continuation_adx: int = 30,
        continuation_ema_sep: float = 0.003,
    ):
        self.symbol = symbol
        self.capital = capital
        self.max_leverage = max_leverage
        self.risk_per_trade_pct = risk_per_trade_pct
        self.stop_atr_mult = stop_atr_mult
        self.trail_atr_mult = trail_atr_mult
        self.trail_activate_atr = trail_activate_atr
        self.rsi_lower = rsi_lower
        self.rsi_upper = rsi_upper
        self.volume_mult = volume_mult
        self.continuation_adx = continuation_adx
        self.continuation_ema_sep = continuation_ema_sep

        self.active = False
        self.in_position = False
        self.position_side: str | None = None
        self.entry_price: float = 0.0
        self.stop_loss: float = 0.0
        self.trailing_stop: float = 0.0
        self.trailing_active = False
        self.highest_since_entry: float = 0.0
        self.lowest_since_entry: float = float("inf")
        self.position_amount: float = 0.0

    def on_candle(
        self,
        idx: int,
        timestamp: object,
        open_: float,
        high: float,
        low: float,
        close: float,
        volume: float,
        indicators: IndicatorResult,
    ) -> list[Order]:
        if not self.active:
            return []

        ts = timestamp if isinstance(timestamp, datetime) else datetime.now()
        orders: list[Order] = []

        ema9 = indicators.ema_9[idx]
        ema21 = indicators.ema_21[idx]
        rsi = indicators.rsi[idx]
        atr = indicators.atr[idx]
        adx = indicators.adx[idx]
        sma_vol = indicators.sma_volume_20[idx]

        if any(np.isnan(x) for x in [ema9, ema21, rsi, atr]):
            return []

        # Manage existing position
        if self.in_position:
            orders.extend(self._manage_position(close, high, low, atr, ema9, ema21, ts))
            return orders

        # Check for new entry signals
        # Need previous candle for crossover detection
        if idx < 1:
            return []

        prev_ema9 = indicators.ema_9[idx - 1]
        prev_ema21 = indicators.ema_21[idx - 1]
        if np.isnan(prev_ema9) or np.isnan(prev_ema21):
            return []

        # Bullish cross: EMA9 crosses above EMA21
        bullish_cross = prev_ema9 <= prev_ema21 and ema9 > ema21
        # Bearish cross: EMA9 crosses below EMA21
        bearish_cross = prev_ema9 >= prev_ema21 and ema9 < ema21

        # Volume filter
        volume_ok = not np.isnan(sma_vol) and volume > sma_vol * self.volume_mult

        # RSI filter
        rsi_ok = self.rsi_lower < rsi < self.rsi_upper

        # Long entry (EMA200 filter removed — EMA9/EMA21 cross provides direction)
        if bullish_cross and rsi_ok and volume_ok:
            order = self._enter_long(close, atr, ts)
            if order:
                orders.append(order)

        # Short entry
        elif bearish_cross and rsi_ok and volume_ok:
            order = self._enter_short(close, atr, ts)
            if order:
                orders.append(order)

        # Momentum continuation: re-entry when ADX strong and EMAs clearly separated
        elif not np.isnan(adx) and adx > self.continuation_adx and volume_ok and rsi_ok:
            if ema9 > ema21 * (1 + self.continuation_ema_sep):
                order = self._enter_long(close, atr, ts)
                if order:
                    orders.append(order)
            elif ema9 < ema21 * (1 - self.continuation_ema_sep):
                order = self._enter_short(close, atr, ts)
                if order:
                    orders.append(order)

        return orders

    def _enter_long(self, price: float, atr: float, ts: datetime) -> Order | None:
        """Enter a long position."""
        risk_amount = self.capital * self.risk_per_trade_pct
        stop_distance = self.stop_atr_mult * atr
        if stop_distance <= 0:
            return None

        position_size_usd = risk_amount / (stop_distance / price)
        max_position = self.capital * self.max_leverage
        position_size_usd = min(position_size_usd, max_position)
        amount = position_size_usd / price

        self.in_position = True
        self.position_side = "long"
        self.entry_price = price
        self.stop_loss = price - stop_distance
        self.trailing_stop = 0
        self.trailing_active = False
        self.highest_since_entry = price
        self.position_amount = amount

        return Order(
            id="",
            symbol=self.symbol,
            side=OrderSide.BUY,
            type=OrderType.MARKET,
            amount=amount,
            strategy=self.name,
            timestamp=ts,
        )

    def _enter_short(self, price: float, atr: float, ts: datetime) -> Order | None:
        """Enter a short position."""
        risk_amount = self.capital * self.risk_per_trade_pct
        stop_distance = self.stop_atr_mult * atr
        if stop_distance <= 0:
            return None

        position_size_usd = risk_amount / (stop_distance / price)
        max_position = self.capital * self.max_leverage
        position_size_usd = min(position_size_usd, max_position)
        amount = position_size_usd / price

        self.in_position = True
        self.position_side = "short"
        self.entry_price = price
        self.stop_loss = price + stop_distance
        self.trailing_stop = 0
        self.trailing_active = False
        self.lowest_since_entry = price
        self.position_amount = amount

        return Order(
            id="",
            symbol=self.symbol,
            side=OrderSide.SELL,
            type=OrderType.MARKET,
            amount=amount,
            strategy=self.name,
            timestamp=ts,
        )

    def _manage_position(
        self,
        close: float,
        high: float,
        low: float,
        atr: float,
        ema9: float,
        ema21: float,
        ts: datetime,
    ) -> list[Order]:
        """Manage stop-loss and trailing stop for open position."""
        orders: list[Order] = []

        if self.position_side == "long":
            self.highest_since_entry = max(self.highest_since_entry, high)

            # Check stop loss
            if low <= self.stop_loss:
                orders.append(self._close_position(self.stop_loss, ts))
                return orders

            # Activate trailing stop when profit > 1 ATR
            if not self.trailing_active:
                if close - self.entry_price > self.trail_activate_atr * atr:
                    self.trailing_active = True
                    self.trailing_stop = self.highest_since_entry - self.trail_atr_mult * atr

            if self.trailing_active:
                new_trail = self.highest_since_entry - self.trail_atr_mult * atr
                self.trailing_stop = max(self.trailing_stop, new_trail)
                if low <= self.trailing_stop:
                    orders.append(self._close_position(self.trailing_stop, ts))
                    return orders

            # EMA bearish cross → exit
            if ema9 < ema21:
                orders.append(self._close_position(close, ts))

        elif self.position_side == "short":
            self.lowest_since_entry = min(self.lowest_since_entry, low)

            if high >= self.stop_loss:
                orders.append(self._close_position(self.stop_loss, ts))
                return orders

            if not self.trailing_active:
                if self.entry_price - close > self.trail_activate_atr * atr:
                    self.trailing_active = True
                    self.trailing_stop = self.lowest_since_entry + self.trail_atr_mult * atr

            if self.trailing_active:
                new_trail = self.lowest_since_entry + self.trail_atr_mult * atr
                self.trailing_stop = min(self.trailing_stop, new_trail)
                if high >= self.trailing_stop:
                    orders.append(self._close_position(self.trailing_stop, ts))
                    return orders

            if ema9 > ema21:
                orders.append(self._close_position(close, ts))

        return orders

    def _close_position(self, price: float, ts: datetime) -> Order:
        """Close the current position."""
        side = OrderSide.SELL if self.position_side == "long" else OrderSide.BUY
        order = Order(
            id="",
            symbol=self.symbol,
            side=side,
            type=OrderType.MARKET,
            amount=self.position_amount,
            strategy=self.name,
            timestamp=ts,
        )
        self.in_position = False
        self.position_side = None
        self.trailing_active = False
        return order

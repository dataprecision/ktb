"""Spot Grid Bot — BTC/USDT.

Places buy/sell grid +-10% from center, ~35 levels, ~0.6-0.7% spacing.
Recalibrate every 24h or if price shifts >5% from center.
Stop loss at -15% below grid bottom.
"""

from datetime import datetime, timedelta

import numpy as np

from ktb.exchange.interface import Fill, Order, OrderSide, OrderType
from ktb.indicators.engine import IndicatorResult
from ktb.strategies.base import BaseStrategy


class GridStrategy(BaseStrategy):
    """Spot grid trading strategy."""

    name = "grid"

    def __init__(
        self,
        symbol: str = "BTC/USDT",
        capital: float = 1200.0,
        grid_range_pct: float = 0.10,
        num_levels: int = 35,
        recalibrate_hours: int = 24,
        recalibrate_shift_pct: float = 0.08,
        stop_loss_pct: float = 0.08,
        min_range_pct: float = 0.04,
        max_range_pct: float = 0.12,
        atr_range_mult: float = 6.0,
    ):
        self.symbol = symbol
        self.capital = capital
        self.grid_range_pct = grid_range_pct
        self.num_levels = num_levels
        self.recalibrate_hours = recalibrate_hours
        self.recalibrate_shift_pct = recalibrate_shift_pct
        self.stop_loss_pct = stop_loss_pct
        self.min_range_pct = min_range_pct
        self.max_range_pct = max_range_pct
        self.atr_range_mult = atr_range_mult

        self.center_price: float | None = None
        self.grid_levels: list[float] = []
        self.last_calibration: datetime | None = None
        self.order_size: float = 0.0
        self.active = False
        self._pending_order_ids: set[str] = set()
        self._filled_buys: dict[float, float] = {}  # level_price -> amount
        self._pending_sells: list[Order] = []  # Sell orders to submit on next candle
        self._grid_spacing: float = 0.0  # Spacing between grid levels

    def _calibrate(self, price: float, timestamp: datetime, atr: float | None = None) -> list[Order]:
        """Set grid center and create buy/sell levels."""
        self.center_price = price
        self.last_calibration = timestamp

        # ATR-adaptive grid range
        if atr is not None and not np.isnan(atr) and price > 0:
            dynamic_range = self.atr_range_mult * atr / price
            effective_range = max(self.min_range_pct, min(self.max_range_pct, dynamic_range))
        else:
            effective_range = self.grid_range_pct

        low_price = price * (1 - effective_range)
        high_price = price * (1 + effective_range)
        step = (high_price - low_price) / (self.num_levels - 1)
        self._grid_spacing = step / price  # As a percentage

        self.grid_levels = [low_price + i * step for i in range(self.num_levels)]
        self.order_size = self.capital / self.num_levels / price

        # Place buy orders below current price
        orders: list[Order] = []
        for level in self.grid_levels:
            if level < price * 0.998:
                orders.append(
                    Order(
                        id="",
                        symbol=self.symbol,
                        side=OrderSide.BUY,
                        type=OrderType.LIMIT,
                        amount=self.order_size,
                        price=round(level, 2),
                        strategy=self.name,
                        timestamp=timestamp,
                    )
                )

        # Add stop loss
        stop_price = low_price * (1 - self.stop_loss_pct)
        orders.append(
            Order(
                id="",
                symbol=self.symbol,
                side=OrderSide.SELL,
                type=OrderType.STOP,
                amount=self.order_size * self.num_levels,
                stop_price=round(stop_price, 2),
                strategy=self.name,
                timestamp=timestamp,
            )
        )

        return orders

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

        # Submit pending sell orders from previous fills
        if self._pending_sells:
            orders.extend(self._pending_sells)
            self._pending_sells = []

        # Get ATR for adaptive grid range
        atr = indicators.atr[idx] if idx < len(indicators.atr) else None

        # Initial calibration
        if self.center_price is None:
            return self._calibrate(close, ts, atr=atr)

        # Check recalibration: time-based or price-shift-based
        needs_recalibration = False
        if self.last_calibration and (ts - self.last_calibration) > timedelta(
            hours=self.recalibrate_hours
        ):
            needs_recalibration = True
        if self.center_price and abs(close - self.center_price) / self.center_price > self.recalibrate_shift_pct:
            needs_recalibration = True

        if needs_recalibration:
            self._filled_buys.clear()
            return self._calibrate(close, ts, atr=atr)

        return orders

    def on_fill(self, fill: Fill) -> list[Order]:
        """When a buy fills, queue a sell at the next grid level up."""
        if fill.strategy != self.name:
            return []

        if fill.side == OrderSide.BUY:
            self._filled_buys[fill.price] = fill.amount
            # Place sell order one grid spacing above the buy price
            sell_price = fill.price * (1 + max(self._grid_spacing, 0.007))
            sell = Order(
                id="",
                symbol=self.symbol,
                side=OrderSide.SELL,
                type=OrderType.LIMIT,
                amount=fill.amount,
                price=round(sell_price, 2),
                strategy=self.name,
                timestamp=fill.timestamp,
            )
            self._pending_sells.append(sell)
            return [sell]

        if fill.side == OrderSide.SELL:
            # Sell filled — grid cycle complete, queue a buy back
            buy_price = fill.price * (1 - max(self._grid_spacing, 0.007))
            buy = Order(
                id="",
                symbol=self.symbol,
                side=OrderSide.BUY,
                type=OrderType.LIMIT,
                amount=fill.amount,
                price=round(buy_price, 2),
                strategy=self.name,
                timestamp=fill.timestamp,
            )
            self._pending_sells.append(buy)  # Reuse pending buffer
            return [buy]

        return []

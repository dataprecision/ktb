"""Funding Rate Arbitrage — BTC.

Long spot + short perp at 1x. Enter when rate > 0.01%, exit when rate < 0% for 3 periods.
Always-on strategy (Layer 3).
"""

from datetime import datetime

from ktb.exchange.interface import Fill, Order, OrderSide, OrderType
from ktb.indicators.engine import IndicatorResult
from ktb.strategies.base import BaseStrategy


class FundingArbStrategy(BaseStrategy):
    """Delta-neutral funding rate arbitrage."""

    name = "funding_arb"

    def __init__(
        self,
        symbol: str = "BTC/USDT",
        perp_symbol: str = "BTC/USDT:USDT",
        capital: float = 300.0,
        entry_rate_threshold: float = 0.00005,  # 0.005%
        exit_rate_threshold: float = 0.0,  # 0%
        exit_consecutive_periods: int = 3,
    ):
        self.symbol = symbol
        self.perp_symbol = perp_symbol
        self.capital = capital
        self.entry_rate_threshold = entry_rate_threshold
        self.exit_rate_threshold = exit_rate_threshold
        self.exit_consecutive_periods = exit_consecutive_periods

        self.active = True  # Always-on strategy
        self.in_position = False
        self.position_amount: float = 0.0
        self.entry_price: float = 0.0
        self.negative_rate_count: int = 0
        self.total_funding_collected: float = 0.0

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
        # Funding arb decisions are driven by funding rates, not candles
        return []

    def check_funding_rate(
        self,
        funding_rate: float,
        current_price: float,
        timestamp: datetime,
    ) -> list[Order]:
        """Check funding rate and decide to enter/exit.

        Delta-neutral: buy spot + sell perp simultaneously.
        When funding rate is positive, shorts receive funding payments.
        """
        orders: list[Order] = []

        if not self.in_position:
            # Enter when rate > threshold
            if funding_rate > self.entry_rate_threshold:
                half_capital = self.capital / 2
                amount = half_capital / current_price

                # Buy spot (hedge leg)
                orders.append(
                    Order(
                        id="",
                        symbol=self.symbol,
                        side=OrderSide.BUY,
                        type=OrderType.MARKET,
                        amount=amount,
                        strategy=self.name,
                        timestamp=timestamp,
                    )
                )

                # Short perp (funding collection leg)
                orders.append(
                    Order(
                        id="",
                        symbol=self.perp_symbol,
                        side=OrderSide.SELL,
                        type=OrderType.MARKET,
                        amount=amount,
                        strategy=self.name,
                        timestamp=timestamp,
                    )
                )

                self.in_position = True
                self.position_amount = amount
                self.entry_price = current_price
                self.negative_rate_count = 0
        else:
            # Track consecutive negative rates
            if funding_rate < self.exit_rate_threshold:
                self.negative_rate_count += 1
            else:
                self.negative_rate_count = 0
                self.total_funding_collected += (
                    funding_rate * self.position_amount * current_price
                )

            # Exit after N consecutive negative periods
            if self.negative_rate_count >= self.exit_consecutive_periods:
                # Close spot long
                orders.append(
                    Order(
                        id="",
                        symbol=self.symbol,
                        side=OrderSide.SELL,
                        type=OrderType.MARKET,
                        amount=self.position_amount,
                        strategy=self.name,
                        timestamp=timestamp,
                    )
                )
                # Close perp short
                orders.append(
                    Order(
                        id="",
                        symbol=self.perp_symbol,
                        side=OrderSide.BUY,
                        type=OrderType.MARKET,
                        amount=self.position_amount,
                        strategy=self.name,
                        timestamp=timestamp,
                    )
                )
                self.in_position = False
                self.position_amount = 0.0

        return orders

"""Base strategy interface."""

from abc import ABC, abstractmethod

from ktb.exchange.interface import Fill, Order
from ktb.indicators.engine import IndicatorResult


class BaseStrategy(ABC):
    """Abstract base for all trading strategies."""

    name: str = "base"
    active: bool = False

    @abstractmethod
    def on_candle(
        self,
        idx: int,
        timestamp: "object",
        open_: float,
        high: float,
        low: float,
        close: float,
        volume: float,
        indicators: IndicatorResult,
    ) -> list[Order]:
        """Called on each new candle. Returns orders to place."""
        ...

    def on_fill(self, fill: Fill) -> list[Order]:
        """Called when an order is filled. Returns reactive orders to place."""
        return []

    def activate(self) -> None:
        """Activate this strategy (regime switch)."""
        self.active = True

    def deactivate(self) -> None:
        """Deactivate this strategy (regime switch). Don't force-close positions."""
        self.active = False

"""Exchange interface protocol and shared types."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Protocol


class OrderSide(str, Enum):
    BUY = "buy"
    SELL = "sell"


class OrderType(str, Enum):
    MARKET = "market"
    LIMIT = "limit"
    STOP = "stop"
    STOP_LIMIT = "stop_limit"


class PositionSide(str, Enum):
    LONG = "long"
    SHORT = "short"


@dataclass
class Order:
    id: str
    symbol: str
    side: OrderSide
    type: OrderType
    amount: float
    price: float | None = None  # None for market orders
    stop_price: float | None = None  # For stop orders
    strategy: str = ""
    timestamp: datetime | None = None
    filled: bool = False
    fill_price: float | None = None
    fee: float = 0.0


@dataclass
class Position:
    symbol: str
    side: PositionSide
    amount: float
    entry_price: float
    unrealized_pnl: float = 0.0
    leverage: int = 1
    strategy: str = ""


@dataclass
class Fill:
    order_id: str
    symbol: str
    side: OrderSide
    amount: float
    price: float
    fee: float
    timestamp: datetime
    strategy: str = ""
    pnl: float = 0.0


@dataclass
class Balance:
    total: float = 0.0
    available: float = 0.0
    locked: float = 0.0


class ExchangeInterface(Protocol):
    """Protocol for exchange operations — implemented by both simulated and live."""

    def place_order(self, order: Order) -> Order: ...
    def cancel_order(self, order_id: str) -> bool: ...
    def get_balance(self) -> Balance: ...
    def get_position(self, symbol: str) -> Position | None: ...
    def get_open_orders(self, symbol: str | None = None) -> list[Order]: ...

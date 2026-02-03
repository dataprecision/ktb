"""Risk manager — validates orders and enforces circuit breakers."""

from collections import deque
from dataclasses import dataclass, field

from ktb.exchange.interface import Order


@dataclass
class RiskState:
    """Track portfolio risk metrics."""

    peak_equity: float = 0.0
    equity_24h_ago: float = 0.0
    equity_7d_ago: float = 0.0
    current_equity: float = 0.0
    momentum_paused: bool = False
    all_paused: bool = False
    size_reduced: bool = False


class RiskManager:
    """Enforce risk rules and circuit breakers."""

    # Ring buffer sizes: at 4h candles, 6 bars = 24h, 42 bars = 7d
    BARS_24H = 6
    BARS_7D = 42

    def __init__(
        self,
        max_leverage: int = 3,
        circuit_24h_pct: float = -0.05,
        circuit_7d_pct: float = -0.10,
        circuit_peak_pct: float = -0.15,
    ):
        self.max_leverage = max_leverage
        self.circuit_24h_pct = circuit_24h_pct
        self.circuit_7d_pct = circuit_7d_pct
        self.circuit_peak_pct = circuit_peak_pct
        self.state = RiskState()
        self._equity_history: deque[float] = deque(maxlen=self.BARS_7D + 1)

    def update_equity(self, equity: float) -> None:
        """Update current equity, peak, and history ring buffer."""
        self.state.current_equity = equity
        if equity > self.state.peak_equity:
            self.state.peak_equity = equity

        self._equity_history.append(equity)

        # Derive 24h-ago and 7d-ago from ring buffer
        if len(self._equity_history) > self.BARS_24H:
            self.state.equity_24h_ago = self._equity_history[-self.BARS_24H - 1]
        if len(self._equity_history) > self.BARS_7D:
            self.state.equity_7d_ago = self._equity_history[-self.BARS_7D - 1]

    def check_circuit_breakers(self) -> None:
        """Check and enforce circuit breakers."""
        equity = self.state.current_equity

        # Reset flags each check (they get re-set if conditions persist)
        self.state.size_reduced = False

        # -15% from peak → PAUSE ALL
        if self.state.peak_equity > 0:
            drawdown_from_peak = (equity - self.state.peak_equity) / self.state.peak_equity
            if drawdown_from_peak <= self.circuit_peak_pct:
                self.state.all_paused = True
                return

        # -10% in 7d → pause momentum
        if self.state.equity_7d_ago > 0:
            change_7d = (equity - self.state.equity_7d_ago) / self.state.equity_7d_ago
            if change_7d <= self.circuit_7d_pct:
                self.state.momentum_paused = True

        # -5% in 24h → reduce position sizes by 50%
        if self.state.equity_24h_ago > 0:
            change_24h = (equity - self.state.equity_24h_ago) / self.state.equity_24h_ago
            if change_24h <= self.circuit_24h_pct:
                self.state.size_reduced = True

    def validate_orders(self, orders: list[Order]) -> list[Order]:
        """Validate and filter orders through risk rules."""
        if self.state.all_paused:
            return []

        approved: list[Order] = []
        for order in orders:
            if self.state.momentum_paused and order.strategy == "momentum":
                continue
            # Apply 50% size reduction when 24h circuit breaker active
            if self.state.size_reduced:
                order.amount *= 0.5
            approved.append(order)

        return approved

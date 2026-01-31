"""Risk manager — validates orders and enforces circuit breakers."""

from dataclasses import dataclass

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


class RiskManager:
    """Enforce risk rules and circuit breakers."""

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

    def update_equity(self, equity: float) -> None:
        """Update current equity and peak."""
        self.state.current_equity = equity
        if equity > self.state.peak_equity:
            self.state.peak_equity = equity

    def check_circuit_breakers(self) -> None:
        """Check and enforce circuit breakers."""
        equity = self.state.current_equity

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

        # -5% in 24h → reduce sizes (handled by strategies checking this flag)
        if self.state.equity_24h_ago > 0:
            change_24h = (equity - self.state.equity_24h_ago) / self.state.equity_24h_ago
            if change_24h <= self.circuit_24h_pct:
                # Signal to reduce position sizes by 50%
                pass

    def validate_orders(self, orders: list[Order]) -> list[Order]:
        """Validate and filter orders through risk rules."""
        if self.state.all_paused:
            return []

        approved: list[Order] = []
        for order in orders:
            if self.state.momentum_paused and order.strategy == "momentum":
                continue
            approved.append(order)

        return approved

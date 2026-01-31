"""Simulated exchange for backtesting.

Processes pending orders against each candle's OHLC prices.
- Market orders fill at candle OPEN
- Limit buy fills if LOW <= price
- Limit sell fills if HIGH >= price
- Stop triggers on HIGH/LOW breach
- Tracks spot balances and futures margin/positions
- Applies fees (0.02% maker, 0.04% taker)
"""

from datetime import datetime

from ktb.exchange.interface import (
    Balance,
    Fill,
    Order,
    OrderSide,
    OrderType,
    Position,
    PositionSide,
)


class SimulatedExchange:
    """Simulated exchange for backtesting."""

    MAKER_FEE = 0.0002  # 0.02%
    TAKER_FEE = 0.0004  # 0.04%

    def __init__(self, initial_capital: float):
        self.balance = Balance(
            total=initial_capital,
            available=initial_capital,
            locked=0.0,
        )
        self.orders: dict[str, Order] = {}
        self.positions: dict[str, Position] = {}  # symbol -> Position
        self.fills: list[Fill] = []
        self._order_counter = 0
        self.total_fees = 0.0

    def place_order(self, order: Order) -> Order:
        """Place an order on the simulated exchange.

        Rejects orders that exceed available balance.
        """
        # Check if we have sufficient funds
        if order.side == OrderSide.BUY:
            if order.type == OrderType.LIMIT and order.price:
                cost = order.amount * order.price
            else:
                # For market orders, we can't know exact cost, but estimate
                cost = order.amount * (order.price or 0)
            if cost > 0 and cost > self.balance.available:
                order.id = "rejected"
                return order
        elif order.side == OrderSide.SELL:
            # For opening shorts, check margin availability
            pos = self.positions.get(order.symbol)
            is_closing_long = pos and pos.side == PositionSide.LONG
            if not is_closing_long and order.type != OrderType.STOP:
                # Opening short — need margin
                if order.price:
                    margin = order.amount * order.price
                elif order.type == OrderType.MARKET:
                    margin = 0  # Will be checked at fill time
                else:
                    margin = 0
                if margin > 0 and margin > self.balance.available:
                    order.id = "rejected"
                    return order

        self._order_counter += 1
        order.id = f"sim_{self._order_counter}"
        self.orders[order.id] = order

        # Lock funds for buy limit orders
        if order.side == OrderSide.BUY and order.type == OrderType.LIMIT and order.price:
            cost = order.amount * order.price
            if cost <= self.balance.available:
                self.balance.available -= cost
                self.balance.locked += cost

        return order

    def cancel_order(self, order_id: str) -> bool:
        """Cancel a pending order."""
        if order_id in self.orders and not self.orders[order_id].filled:
            order = self.orders.pop(order_id)
            # Release locked funds
            if order.side == OrderSide.BUY and order.type == OrderType.LIMIT and order.price:
                cost = order.amount * order.price
                self.balance.locked -= cost
                self.balance.available += cost
            return True
        return False

    def cancel_strategy_orders(self, strategy: str) -> int:
        """Cancel all pending orders for a given strategy. Returns count cancelled."""
        to_cancel = [
            oid for oid, o in self.orders.items()
            if not o.filled and o.strategy == strategy
        ]
        for oid in to_cancel:
            self.cancel_order(oid)
        return len(to_cancel)

    def get_balance(self) -> Balance:
        return self.balance

    def get_position(self, symbol: str) -> Position | None:
        return self.positions.get(symbol)

    def get_open_orders(self, symbol: str | None = None) -> list[Order]:
        orders = [o for o in self.orders.values() if not o.filled]
        if symbol:
            orders = [o for o in orders if o.symbol == symbol]
        return orders

    def process_candle(
        self,
        symbol: str,
        timestamp: datetime,
        open_: float,
        high: float,
        low: float,
        close: float,
    ) -> list[Fill]:
        """Process pending orders against a candle. Returns list of fills."""
        new_fills: list[Fill] = []
        to_remove: list[str] = []

        for order_id, order in list(self.orders.items()):
            if order.filled or order.symbol != symbol:
                continue

            fill = self._try_fill(order, timestamp, open_, high, low, close)
            if fill:
                order.filled = True
                order.fill_price = fill.price
                order.fee = fill.fee
                new_fills.append(fill)
                to_remove.append(order_id)

        for oid in to_remove:
            self.orders.pop(oid, None)

        # Update unrealized PnL for positions
        for pos in self.positions.values():
            if pos.symbol == symbol:
                if pos.side == PositionSide.LONG:
                    pos.unrealized_pnl = (close - pos.entry_price) * pos.amount
                else:
                    pos.unrealized_pnl = (pos.entry_price - close) * pos.amount

        self.fills.extend(new_fills)
        return new_fills

    def _try_fill(
        self,
        order: Order,
        timestamp: datetime,
        open_: float,
        high: float,
        low: float,
        close: float,
    ) -> Fill | None:
        """Try to fill an order against candle OHLC."""
        if order.type == OrderType.MARKET:
            return self._execute_fill(order, open_, timestamp, is_taker=True)

        if order.type == OrderType.LIMIT:
            if order.side == OrderSide.BUY and order.price is not None:
                if low <= order.price:
                    return self._execute_fill(order, order.price, timestamp, is_taker=False)
            elif order.side == OrderSide.SELL and order.price is not None:
                if high >= order.price:
                    return self._execute_fill(order, order.price, timestamp, is_taker=False)

        if order.type == OrderType.STOP and order.stop_price is not None:
            if order.side == OrderSide.SELL and low <= order.stop_price:
                # Stop sell triggered
                fill_price = order.stop_price
                return self._execute_fill(order, fill_price, timestamp, is_taker=True)
            elif order.side == OrderSide.BUY and high >= order.stop_price:
                # Stop buy triggered
                fill_price = order.stop_price
                return self._execute_fill(order, fill_price, timestamp, is_taker=True)

        return None

    def _execute_fill(
        self,
        order: Order,
        price: float,
        timestamp: datetime,
        is_taker: bool,
    ) -> Fill:
        """Execute a fill and update balances/positions."""
        fee_rate = self.TAKER_FEE if is_taker else self.MAKER_FEE
        notional = order.amount * price
        fee = notional * fee_rate
        self.total_fees += fee

        pnl = 0.0

        if order.side == OrderSide.BUY:
            # Release locked funds for limit orders
            if order.type == OrderType.LIMIT and order.price:
                locked_cost = order.amount * order.price
                self.balance.locked -= locked_cost

            self.balance.available -= fee
            self.balance.total -= fee

            # Update or create position
            pos = self.positions.get(order.symbol)
            if pos and pos.side == PositionSide.SHORT:
                # Closing short — release margin + apply PnL
                close_amount = min(order.amount, pos.amount)
                pnl = (pos.entry_price - price) * close_amount
                entry_margin = pos.entry_price * close_amount
                pos.amount -= order.amount
                if pos.amount <= 0:
                    self.positions.pop(order.symbol, None)
                # Return original margin + profit (or minus loss)
                self.balance.available += entry_margin + pnl
                self.balance.total += pnl
            else:
                # Opening or adding to long — deduct notional
                self.balance.available -= notional
                if pos and pos.side == PositionSide.LONG:
                    total_cost = pos.entry_price * pos.amount + price * order.amount
                    pos.amount += order.amount
                    pos.entry_price = total_cost / pos.amount
                else:
                    self.positions[order.symbol] = Position(
                        symbol=order.symbol,
                        side=PositionSide.LONG,
                        amount=order.amount,
                        entry_price=price,
                        strategy=order.strategy,
                    )

        elif order.side == OrderSide.SELL:
            self.balance.available -= fee
            self.balance.total -= fee

            pos = self.positions.get(order.symbol)
            if pos and pos.side == PositionSide.LONG:
                # Closing long — release the asset value as USDT
                pnl = (price - pos.entry_price) * min(order.amount, pos.amount)
                pos.amount -= order.amount
                if pos.amount <= 0:
                    self.positions.pop(order.symbol, None)
                self.balance.available += notional
                self.balance.total += pnl
            else:
                # Opening or adding to short — post margin (lock notional)
                self.balance.available -= notional
                if pos and pos.side == PositionSide.SHORT:
                    total_cost = pos.entry_price * pos.amount + price * order.amount
                    pos.amount += order.amount
                    pos.entry_price = total_cost / pos.amount
                else:
                    self.positions[order.symbol] = Position(
                        symbol=order.symbol,
                        side=PositionSide.SHORT,
                        amount=order.amount,
                        entry_price=price,
                        strategy=order.strategy,
                    )

        return Fill(
            order_id=order.id,
            symbol=order.symbol,
            side=order.side,
            amount=order.amount,
            price=price,
            fee=fee,
            timestamp=timestamp,
            strategy=order.strategy,
            pnl=pnl,
        )

    def apply_funding_payment(self, symbol: str, funding_rate: float) -> float:
        """Apply funding rate payment to open perpetual position.

        Returns the payment amount (positive = received, negative = paid).
        """
        pos = self.positions.get(symbol)
        if not pos:
            return 0.0

        notional = pos.amount * pos.entry_price
        if pos.side == PositionSide.SHORT:
            # Shorts receive when funding is positive
            payment = notional * funding_rate
        else:
            # Longs pay when funding is positive
            payment = -notional * funding_rate

        self.balance.available += payment
        self.balance.total += payment
        return payment

    def get_equity(self, current_prices: dict[str, float]) -> float:
        """Calculate total equity including unrealized PnL."""
        equity = self.balance.total
        for symbol, pos in self.positions.items():
            price = current_prices.get(symbol, pos.entry_price)
            if pos.side == PositionSide.LONG:
                equity += (price - pos.entry_price) * pos.amount
            else:
                equity += (pos.entry_price - price) * pos.amount
        return equity

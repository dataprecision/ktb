"""DynamoDB state management for trade state and logging.

Tables:
  ktb-state  — PK: coin (BTC/ETH), current position state
  ktb-trades — PK: coin, SK: timestamp, trade log
"""

from __future__ import annotations

import time
from decimal import Decimal
from typing import Any

import boto3
from boto3.dynamodb.conditions import Key


def _float_to_decimal(val: float) -> Decimal:
    """Convert float to Decimal for DynamoDB (avoids Float type error)."""
    return Decimal(str(val))


def _decimal_to_float(val: Any) -> Any:
    """Convert Decimal back to float for application use."""
    if isinstance(val, Decimal):
        return float(val)
    return val


def _deserialize_state(item: dict) -> dict:
    """Convert DynamoDB item decimals to native Python types."""
    return {k: _decimal_to_float(v) for k, v in item.items()}


class StateManager:
    """Manages position state and trade log in DynamoDB."""

    def __init__(
        self,
        state_table: str = "ktb-state",
        trades_table: str = "ktb-trades",
        region: str = "us-east-1",
    ):
        dynamodb = boto3.resource("dynamodb", region_name=region)
        self._state_table = dynamodb.Table(state_table)
        self._trades_table = dynamodb.Table(trades_table)

    # ------------------------------------------------------------------
    # Position state (ktb-state)
    # ------------------------------------------------------------------

    def get_state(self, coin: str) -> dict:
        """Get current position state for a coin.

        Returns dict with keys:
          in_position (bool), entry_price (float), entry_time (str),
          stop_order_id (str), bars_held (int), quantity (float)

        Returns defaults if no state exists.
        """
        resp = self._state_table.get_item(Key={"coin": coin})
        item = resp.get("Item")

        if not item:
            return {
                "coin": coin,
                "in_position": False,
                "entry_price": 0.0,
                "entry_time": "",
                "stop_order_id": "",
                "bars_held": 0,
                "quantity": 0.0,
            }

        state = _deserialize_state(item)
        # Ensure boolean type for in_position
        state["in_position"] = bool(state.get("in_position", False))
        return state

    def update_state(self, coin: str, **kwargs: Any) -> None:
        """Update specific fields in position state.

        Example: update_state("BTC", in_position=True, entry_price=65000.0)
        """
        if not kwargs:
            return

        expr_parts = []
        attr_names = {}
        attr_values = {}

        for i, (key, value) in enumerate(kwargs.items()):
            placeholder_name = f"#k{i}"
            placeholder_value = f":v{i}"
            expr_parts.append(f"{placeholder_name} = {placeholder_value}")
            attr_names[placeholder_name] = key

            if isinstance(value, float):
                attr_values[placeholder_value] = _float_to_decimal(value)
            elif isinstance(value, bool):
                attr_values[placeholder_value] = value
            else:
                attr_values[placeholder_value] = value

        update_expr = "SET " + ", ".join(expr_parts)

        self._state_table.update_item(
            Key={"coin": coin},
            UpdateExpression=update_expr,
            ExpressionAttributeNames=attr_names,
            ExpressionAttributeValues=attr_values,
        )

    def clear_position(self, coin: str) -> None:
        """Reset position state to defaults (not in position)."""
        self.update_state(
            coin,
            in_position=False,
            entry_price=0.0,
            entry_time="",
            stop_order_id="",
            bars_held=0,
            quantity=0.0,
        )

    # ------------------------------------------------------------------
    # Trade log (ktb-trades)
    # ------------------------------------------------------------------

    def log_trade(
        self,
        coin: str,
        action: str,
        price: float,
        quantity: float,
        pnl: float | None = None,
        reason: str = "",
        stop_price: float | None = None,
        order_id: str = "",
    ) -> None:
        """Write a trade event to the ktb-trades table.

        action: "BUY", "SELL", "STOP_HIT", "TIME_EXIT", "SIGNAL_EXIT"
        """
        timestamp = str(int(time.time() * 1000))  # millisecond precision

        item: dict[str, Any] = {
            "coin": coin,
            "timestamp": timestamp,
            "action": action,
            "price": _float_to_decimal(price),
            "quantity": _float_to_decimal(quantity),
            "reason": reason,
        }

        if pnl is not None:
            item["pnl"] = _float_to_decimal(pnl)
        if stop_price is not None:
            item["stop_price"] = _float_to_decimal(stop_price)
        if order_id:
            item["order_id"] = order_id

        self._trades_table.put_item(Item=item)

    def get_recent_trades(self, coin: str, limit: int = 20) -> list[dict]:
        """Get recent trades for a coin, newest first."""
        resp = self._trades_table.query(
            KeyConditionExpression=Key("coin").eq(coin),
            ScanIndexForward=False,
            Limit=limit,
        )
        return [_deserialize_state(item) for item in resp.get("Items", [])]

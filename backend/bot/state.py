"""PostgreSQL state management for trade state and logging.

Replaces DynamoDB-based state.py from Lambda deployment.

Tables (auto-created on first run):
  bot_state  — coin (PK), position state fields
  bot_trades — id (serial PK), coin, timestamp, action, price, etc.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import psycopg2
import psycopg2.extras

logger = logging.getLogger(__name__)

CREATE_TABLES_SQL = """
CREATE TABLE IF NOT EXISTS bot_state (
    coin        TEXT PRIMARY KEY,
    in_position BOOLEAN NOT NULL DEFAULT FALSE,
    entry_price DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    entry_time  TEXT NOT NULL DEFAULT '',
    stop_order_id TEXT NOT NULL DEFAULT '',
    bars_held   INTEGER NOT NULL DEFAULT 0,
    quantity    DOUBLE PRECISION NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS bot_trades (
    id          SERIAL PRIMARY KEY,
    coin        TEXT NOT NULL,
    timestamp   BIGINT NOT NULL,
    action      TEXT NOT NULL,
    price       DOUBLE PRECISION NOT NULL,
    quantity    DOUBLE PRECISION NOT NULL DEFAULT 0.0,
    pnl         DOUBLE PRECISION,
    reason      TEXT NOT NULL DEFAULT '',
    stop_price  DOUBLE PRECISION,
    order_id    TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_bot_trades_coin_ts ON bot_trades(coin, timestamp DESC);
"""


class StateManager:
    """Manages position state and trade log in PostgreSQL."""

    def __init__(self, dsn: str):
        """Initialize with a PostgreSQL DSN (e.g. 'dbname=ktb user=ktb')."""
        self._conn = psycopg2.connect(dsn)
        self._conn.autocommit = True
        self._ensure_tables()

    def _ensure_tables(self) -> None:
        with self._conn.cursor() as cur:
            cur.execute(CREATE_TABLES_SQL)

    def close(self) -> None:
        self._conn.close()

    # ------------------------------------------------------------------
    # Position state (bot_state)
    # ------------------------------------------------------------------

    def get_state(self, coin: str) -> dict:
        with self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("SELECT * FROM bot_state WHERE coin = %s", (coin,))
            row = cur.fetchone()

        if not row:
            return {
                "coin": coin,
                "in_position": False,
                "entry_price": 0.0,
                "entry_time": "",
                "stop_order_id": "",
                "bars_held": 0,
                "quantity": 0.0,
            }

        return dict(row)

    def update_state(self, coin: str, **kwargs: Any) -> None:
        if not kwargs:
            return

        # Upsert: insert default row if not exists, then update
        with self._conn.cursor() as cur:
            cur.execute(
                "INSERT INTO bot_state (coin) VALUES (%s) ON CONFLICT (coin) DO NOTHING",
                (coin,),
            )

            set_parts = []
            values = []
            for key, value in kwargs.items():
                set_parts.append(f"{key} = %s")
                values.append(value)
            values.append(coin)

            cur.execute(
                f"UPDATE bot_state SET {', '.join(set_parts)} WHERE coin = %s",
                values,
            )

    def clear_position(self, coin: str) -> None:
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
    # Trade log (bot_trades)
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
        timestamp = int(time.time() * 1000)

        with self._conn.cursor() as cur:
            cur.execute(
                """INSERT INTO bot_trades
                   (coin, timestamp, action, price, quantity, pnl, reason, stop_price, order_id)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (coin, timestamp, action, price, quantity, pnl, reason, stop_price, order_id),
            )

    def get_recent_trades(self, coin: str, limit: int = 20) -> list[dict]:
        with self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                "SELECT * FROM bot_trades WHERE coin = %s ORDER BY timestamp DESC LIMIT %s",
                (coin, limit),
            )
            return [dict(row) for row in cur.fetchall()]

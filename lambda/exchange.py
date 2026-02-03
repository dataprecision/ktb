"""Binance exchange operations — thin async wrapper around CCXT.

Handles candle fetching, balance queries, order management.
Supports testnet via constructor flag.
"""

from __future__ import annotations

import logging
from typing import Any

import ccxt.async_support as ccxt_async

logger = logging.getLogger(__name__)


class BinanceClient:
    """Async Binance client for the signal-gated momentum strategy."""

    def __init__(self, api_key: str, secret: str, testnet: bool = True):
        self._exchange = ccxt_async.binance({
            "apiKey": api_key,
            "secret": secret,
            "enableRateLimit": True,
            "options": {"defaultType": "spot"},
        })
        if testnet:
            self._exchange.set_sandbox_mode(True)

    async def close(self) -> None:
        await self._exchange.close()

    # ------------------------------------------------------------------
    # Data fetching
    # ------------------------------------------------------------------

    async def fetch_12h_candles(self, symbol: str, limit: int = 200) -> list[list]:
        """Fetch recent 12h OHLCV candles.

        Returns list of [timestamp_ms, open, high, low, close, volume].
        """
        return await self._exchange.fetch_ohlcv(
            symbol, timeframe="12h", limit=limit
        )

    async def fetch_daily_candles(self, symbol: str, limit: int = 120) -> list[list]:
        """Fetch recent daily OHLCV candles."""
        return await self._exchange.fetch_ohlcv(
            symbol, timeframe="1d", limit=limit
        )

    # ------------------------------------------------------------------
    # Account queries
    # ------------------------------------------------------------------

    async def get_balance(self, asset: str = "USDT") -> float:
        """Get free balance for an asset."""
        balance = await self._exchange.fetch_balance()
        return float(balance.get(asset, {}).get("free", 0.0))

    async def get_asset_balance(self, asset: str) -> float:
        """Get free balance for a specific crypto asset (e.g. BTC, ETH)."""
        balance = await self._exchange.fetch_balance()
        return float(balance.get(asset, {}).get("free", 0.0))

    async def get_open_orders(self, symbol: str) -> list[dict]:
        """Get all open orders for a symbol."""
        return await self._exchange.fetch_open_orders(symbol)

    async def get_ticker(self, symbol: str) -> dict:
        """Get current ticker (last price, bid, ask)."""
        return await self._exchange.fetch_ticker(symbol)

    # ------------------------------------------------------------------
    # Order management
    # ------------------------------------------------------------------

    async def market_buy(self, symbol: str, usdt_amount: float) -> dict:
        """Market buy with a USDT amount (quoteOrderQty).

        Returns order info with fill details.
        """
        # ccxt's create_market_buy_order with cost param uses quoteOrderQty
        order = await self._exchange.create_market_buy_order(
            symbol, None, params={"quoteOrderQty": usdt_amount}
        )
        logger.info(
            "market_buy executed: %s amount=$%.2f fill_price=%.4f filled=%.6f",
            symbol, usdt_amount, order.get("average", 0), order.get("filled", 0),
        )
        return order

    async def market_sell(self, symbol: str, quantity: float) -> dict:
        """Market sell a specific quantity of the base asset."""
        order = await self._exchange.create_market_sell_order(symbol, quantity)
        logger.info(
            "market_sell executed: %s qty=%.6f fill_price=%.4f",
            symbol, quantity, order.get("average", 0),
        )
        return order

    async def place_stop_loss(
        self,
        symbol: str,
        quantity: float,
        stop_price: float,
        limit_price: float,
    ) -> dict:
        """Place a stop-limit sell order (exchange-native stop loss).

        stop_price: trigger price
        limit_price: sell limit price (slightly below stop to ensure fill)
        """
        order = await self._exchange.create_order(
            symbol,
            type="STOP_LOSS_LIMIT",
            side="sell",
            amount=quantity,
            price=limit_price,
            params={
                "stopPrice": stop_price,
                "timeInForce": "GTC",
            },
        )
        logger.info(
            "stop_loss placed: %s qty=%.6f stop=%.4f limit=%.4f order_id=%s",
            symbol, quantity, stop_price, limit_price, order.get("id"),
        )
        return order

    async def cancel_order(self, symbol: str, order_id: str) -> bool:
        """Cancel a specific order. Returns True if cancelled."""
        try:
            await self._exchange.cancel_order(order_id, symbol)
            logger.info("order cancelled: %s order_id=%s", symbol, order_id)
            return True
        except ccxt_async.OrderNotFound:
            logger.warning("order not found (already filled/cancelled): %s", order_id)
            return False

    async def cancel_all_orders(self, symbol: str) -> int:
        """Cancel all open orders for a symbol. Returns count cancelled."""
        orders = await self.get_open_orders(symbol)
        cancelled = 0
        for order in orders:
            if await self.cancel_order(symbol, order["id"]):
                cancelled += 1
        return cancelled

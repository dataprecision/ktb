"""Lambda handler — runs every 12h via EventBridge.

Signal-gated momentum strategy for BTC/USDT + ETH/USDT spot.
Stateless execution — Binance holds position state,
DynamoDB holds trade log and entry metadata.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

import boto3
import numpy as np

from exchange import BinanceClient
from signals import (
    ALLOCATION_USDT,
    SYMBOLS,
    compute_entry_signal,
    compute_exit_signal,
    compute_gate,
    compute_stop_limit_price,
    compute_stop_price,
    should_time_exit,
)
from notify import send_summary
from state import StateManager

logger = logging.getLogger()
logger.setLevel(logging.INFO)

COINS = ["BTC", "ETH"]


def _get_secrets() -> tuple[str, str]:
    """Load Binance API key + secret from Secrets Manager."""
    secret_arn = os.environ.get("BINANCE_SECRET_ARN", "")
    region = os.environ.get("AWS_REGION", "us-east-1")

    client = boto3.client("secretsmanager", region_name=region)
    resp = client.get_secret_value(SecretId=secret_arn)
    secret = json.loads(resp["SecretString"])
    return secret["api_key"], secret["api_secret"]


def _extract_closes(candles: list[list]) -> np.ndarray:
    """Extract close prices from CCXT OHLCV candle list."""
    return np.array([c[4] for c in candles], dtype=np.float64)


async def _run(event: dict) -> dict:
    """Async core — fetches data, computes signals, executes trades."""
    testnet = os.environ.get("TESTNET", "true").lower() == "true"
    region = os.environ.get("AWS_REGION", "us-east-1")

    # 1. Load secrets and init clients
    api_key, api_secret = _get_secrets()
    exchange = BinanceClient(api_key, api_secret, testnet=testnet)
    state_table = os.environ.get("STATE_TABLE", "ktb-state")
    trades_table = os.environ.get("TRADES_TABLE", "ktb-trades")
    state_mgr = StateManager(
        state_table=state_table,
        trades_table=trades_table,
        region=region,
    )

    summary: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "testnet": testnet,
        "coins": {},
    }

    try:
        # 2. Fetch candle data
        btc_12h_raw = await exchange.fetch_12h_candles(SYMBOLS["BTC"], limit=200)
        eth_12h_raw = await exchange.fetch_12h_candles(SYMBOLS["ETH"], limit=200)
        btc_daily_raw = await exchange.fetch_daily_candles(SYMBOLS["BTC"], limit=120)

        btc_12h_closes = _extract_closes(btc_12h_raw)
        eth_12h_closes = _extract_closes(eth_12h_raw)
        btc_daily_closes = _extract_closes(btc_daily_raw)

        # For ETH, we also need daily closes for the exit signal check.
        # We derive ETH daily from 12h candles by taking every 2nd close.
        # But for proper daily EMA we fetch ETH daily too.
        eth_daily_raw = await exchange.fetch_daily_candles(SYMBOLS["ETH"], limit=120)
        eth_daily_closes = _extract_closes(eth_daily_raw)

        # 3. Compute gate signal (Layer 1)
        gate_on = compute_gate(btc_daily_closes)
        summary["gate_on"] = gate_on
        logger.info("Gate signal: %s", "ON" if gate_on else "OFF")

        # Map coin -> candle data
        candle_data = {
            "BTC": {
                "closes_12h": btc_12h_closes,
                "daily_closes": btc_daily_closes,
                "current_price": float(btc_12h_closes[-1]),
            },
            "ETH": {
                "closes_12h": eth_12h_closes,
                "daily_closes": eth_daily_closes,
                "current_price": float(eth_12h_closes[-1]),
            },
        }

        # 4. Process each coin
        for coin in COINS:
            coin_summary = await _process_coin(
                coin=coin,
                exchange=exchange,
                state_mgr=state_mgr,
                gate_on=gate_on,
                closes_12h=candle_data[coin]["closes_12h"],
                daily_closes=candle_data[coin]["daily_closes"],
                current_price=candle_data[coin]["current_price"],
            )
            summary["coins"][coin] = coin_summary

        # 5. Gather data for email summary
        balances = {
            "USDT": await exchange.get_balance("USDT"),
            "BTC": await exchange.get_asset_balance("BTC"),
            "ETH": await exchange.get_asset_balance("ETH"),
        }
        states = {coin: state_mgr.get_state(coin) for coin in COINS}

    finally:
        await exchange.close()

    # 6. Send email notification
    try:
        trade_history = {coin: state_mgr.get_recent_trades(coin, limit=50) for coin in COINS}
        send_summary(summary, balances, states, trade_history)
    except Exception as e:
        logger.error("Failed to send notification: %s", e)

    logger.info("Execution summary: %s", json.dumps(summary, default=str))
    return summary


async def _process_coin(
    coin: str,
    exchange: BinanceClient,
    state_mgr: StateManager,
    gate_on: bool,
    closes_12h: np.ndarray,
    daily_closes: np.ndarray,
    current_price: float,
) -> dict:
    """Process a single coin — check state, evaluate signals, execute trades."""
    symbol = SYMBOLS[coin]
    base_asset = coin  # BTC or ETH
    result: dict[str, Any] = {"action": "HOLD", "price": current_price}

    # Load DynamoDB state
    state = state_mgr.get_state(coin)
    logger.info(
        "State for %s: in_position=%s bars_held=%s entry_price=%s",
        coin, state["in_position"], state["bars_held"], state["entry_price"],
    )

    # Check actual Binance balance to detect stop-loss fills between runs
    asset_balance = await exchange.get_asset_balance(base_asset)
    open_orders = await exchange.get_open_orders(symbol)

    # Detect if stop was hit between runs:
    # DynamoDB says in_position but we have no asset and no open orders
    if state["in_position"] and asset_balance < 0.00001 and len(open_orders) == 0:
        # Stop was hit — Binance executed the stop order
        pnl_pct = ((current_price - state["entry_price"]) / state["entry_price"]) * 100
        logger.info("Stop-loss detected for %s. PnL ~ %.2f%%", coin, pnl_pct)

        state_mgr.log_trade(
            coin=coin,
            action="STOP_HIT",
            price=current_price,  # approximate — actual fill was between runs
            quantity=state["quantity"],
            pnl=pnl_pct,
            reason=f"Exchange stop-loss executed between runs",
        )
        state_mgr.clear_position(coin)
        state["in_position"] = False
        result["action"] = "STOP_HIT_DETECTED"
        result["pnl_pct"] = round(pnl_pct, 2)
        return result

    # --- IN POSITION ---
    if state["in_position"]:
        # Increment bars_held
        new_bars = state["bars_held"] + 1
        state_mgr.update_state(coin, bars_held=new_bars)

        # Check time exit (Layer 5)
        if should_time_exit(state["entry_price"], current_price, new_bars):
            pnl_pct = ((current_price - state["entry_price"]) / state["entry_price"]) * 100
            logger.info("Time exit for %s: bars=%d return=%.2f%%", coin, new_bars, pnl_pct)

            # Cancel stop order, market sell
            await exchange.cancel_all_orders(symbol)
            sell_order = await exchange.market_sell(symbol, state["quantity"])

            state_mgr.log_trade(
                coin=coin,
                action="TIME_EXIT",
                price=float(sell_order.get("average", current_price)),
                quantity=state["quantity"],
                pnl=pnl_pct,
                reason=f"<+1% after {new_bars} bars ({new_bars * 12}h)",
                order_id=sell_order.get("id", ""),
            )
            state_mgr.clear_position(coin)
            result["action"] = "TIME_EXIT"
            result["pnl_pct"] = round(pnl_pct, 2)
            return result

        # Check signal exit (Layer 2 reversal)
        exit_signal = compute_exit_signal(closes_12h, daily_closes)
        if exit_signal or not gate_on:
            pnl_pct = ((current_price - state["entry_price"]) / state["entry_price"]) * 100
            reason = "gate_off" if not gate_on else "ema_bearish"
            logger.info("Signal exit for %s: reason=%s pnl=%.2f%%", coin, reason, pnl_pct)

            await exchange.cancel_all_orders(symbol)
            sell_order = await exchange.market_sell(symbol, state["quantity"])

            state_mgr.log_trade(
                coin=coin,
                action="SIGNAL_EXIT",
                price=float(sell_order.get("average", current_price)),
                quantity=state["quantity"],
                pnl=pnl_pct,
                reason=reason,
                order_id=sell_order.get("id", ""),
            )
            state_mgr.clear_position(coin)
            result["action"] = "SIGNAL_EXIT"
            result["reason"] = reason
            result["pnl_pct"] = round(pnl_pct, 2)
            return result

        # Verify stop order still exists — replace if missing
        has_stop = any(
            o.get("type") in ("stop_loss_limit", "STOP_LOSS_LIMIT")
            for o in open_orders
        )
        if not has_stop:
            logger.warning("Stop order missing for %s — replacing", coin)
            stop_price = compute_stop_price(coin, state["entry_price"])
            limit_price = compute_stop_limit_price(coin, state["entry_price"])
            stop_order = await exchange.place_stop_loss(
                symbol, state["quantity"], stop_price, limit_price,
            )
            state_mgr.update_state(coin, stop_order_id=stop_order.get("id", ""))

        result["action"] = "HOLD"
        result["bars_held"] = new_bars
        return result

    # --- NOT IN POSITION ---
    if not gate_on:
        result["action"] = "NO_ENTRY_GATE_OFF"
        return result

    # Check entry signal (Layers 2 + 3)
    entry_signal = compute_entry_signal(closes_12h, daily_closes, gate_on)
    if not entry_signal:
        result["action"] = "NO_ENTRY_NO_SIGNAL"
        return result

    # Execute entry
    allocation = ALLOCATION_USDT[coin]
    usdt_balance = await exchange.get_balance("USDT")

    if usdt_balance < allocation * 0.95:
        logger.warning(
            "Insufficient USDT for %s: have=%.2f need=%.2f",
            coin, usdt_balance, allocation,
        )
        result["action"] = "NO_ENTRY_INSUFFICIENT_FUNDS"
        result["usdt_available"] = round(usdt_balance, 2)
        return result

    # Market buy
    buy_order = await exchange.market_buy(symbol, allocation)
    fill_price = float(buy_order.get("average", current_price))
    fill_qty = float(buy_order.get("filled", 0))

    if fill_qty <= 0:
        logger.error("Buy order filled 0 quantity for %s", coin)
        result["action"] = "ENTRY_FAILED"
        return result

    # Place stop-loss
    stop_price = compute_stop_price(coin, fill_price)
    limit_price = compute_stop_limit_price(coin, fill_price)
    stop_order = await exchange.place_stop_loss(
        symbol, fill_qty, stop_price, limit_price,
    )

    # Update state
    now_iso = datetime.now(timezone.utc).isoformat()
    state_mgr.update_state(
        coin,
        in_position=True,
        entry_price=fill_price,
        entry_time=now_iso,
        stop_order_id=stop_order.get("id", ""),
        bars_held=0,
        quantity=fill_qty,
    )

    state_mgr.log_trade(
        coin=coin,
        action="BUY",
        price=fill_price,
        quantity=fill_qty,
        stop_price=stop_price,
        order_id=buy_order.get("id", ""),
        reason=f"entry signal: gate+ema+bb",
    )

    result["action"] = "ENTRY"
    result["fill_price"] = round(fill_price, 2)
    result["quantity"] = fill_qty
    result["stop_price"] = round(stop_price, 2)

    logger.info(
        "ENTRY %s: price=%.2f qty=%.6f stop=%.2f",
        coin, fill_price, fill_qty, stop_price,
    )
    return result


def lambda_handler(event: dict, context: Any) -> dict:
    """AWS Lambda entry point — runs every 12h."""
    logger.info("Lambda invoked: event=%s", json.dumps(event, default=str))

    result = asyncio.get_event_loop().run_until_complete(_run(event))

    return {
        "statusCode": 200,
        "body": json.dumps(result, default=str),
    }

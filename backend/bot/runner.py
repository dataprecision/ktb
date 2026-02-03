"""Standalone trading bot runner — replaces AWS Lambda handler.

Runs every 12h via cron/systemd on OCI VM.
Uses PostgreSQL for state (replaces DynamoDB) and Telegram for alerts (replaces SNS).

Usage:
    python -m bot.runner                  # default: testnet
    python -m bot.runner --live           # mainnet
    python -m bot.runner --dry-run        # no trades, just signals
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

# Load .env from bot directory
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

# These modules have no AWS dependencies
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

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("ktb.bot")

COINS = ["BTC", "ETH"]


def _extract_closes(candles: list[list]) -> np.ndarray:
    return np.array([c[4] for c in candles], dtype=np.float64)


async def run(testnet: bool = True, dry_run: bool = False) -> dict:
    """Main execution — fetches data, computes signals, executes trades."""
    api_key = os.environ.get("BINANCE_API_KEY", "")
    api_secret = os.environ.get("BINANCE_API_SECRET", "")
    db_dsn = os.environ.get("DATABASE_DSN", "dbname=ktb user=ktb password=ktb_prod_2024")

    if not api_key or not api_secret:
        logger.error("BINANCE_API_KEY and BINANCE_API_SECRET must be set in .env")
        sys.exit(1)

    exchange = BinanceClient(api_key, api_secret, testnet=testnet)
    state_mgr = StateManager(dsn=db_dsn)

    summary: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "testnet": testnet,
        "dry_run": dry_run,
        "coins": {},
    }

    balances: dict[str, float] = {"USDT": 0, "BTC": 0, "ETH": 0}
    states: dict[str, dict] = {}

    try:
        # Fetch candle data
        btc_12h_raw = await exchange.fetch_12h_candles(SYMBOLS["BTC"], limit=200)
        eth_12h_raw = await exchange.fetch_12h_candles(SYMBOLS["ETH"], limit=200)
        btc_daily_raw = await exchange.fetch_daily_candles(SYMBOLS["BTC"], limit=120)
        eth_daily_raw = await exchange.fetch_daily_candles(SYMBOLS["ETH"], limit=120)

        btc_12h_closes = _extract_closes(btc_12h_raw)
        eth_12h_closes = _extract_closes(eth_12h_raw)
        btc_daily_closes = _extract_closes(btc_daily_raw)
        eth_daily_closes = _extract_closes(eth_daily_raw)

        # Gate signal (Layer 1)
        gate_on = compute_gate(btc_daily_closes)
        summary["gate_on"] = gate_on
        logger.info("Gate signal: %s", "ON" if gate_on else "OFF")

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

        # Process each coin
        for coin in COINS:
            coin_summary = await _process_coin(
                coin=coin,
                exchange=exchange,
                state_mgr=state_mgr,
                gate_on=gate_on,
                closes_12h=candle_data[coin]["closes_12h"],
                daily_closes=candle_data[coin]["daily_closes"],
                current_price=candle_data[coin]["current_price"],
                dry_run=dry_run,
            )
            summary["coins"][coin] = coin_summary

        # Balances
        balances = {
            "USDT": await exchange.get_balance("USDT"),
            "BTC": await exchange.get_asset_balance("BTC"),
            "ETH": await exchange.get_asset_balance("ETH"),
        }
        states = {coin: state_mgr.get_state(coin) for coin in COINS}

    except Exception as e:
        logger.error("Bot execution failed: %s", e)
        summary["error"] = str(e)
    finally:
        await exchange.close()

    # Send Telegram notification (always — even on failure, so you know something broke)
    try:
        trade_history = {coin: state_mgr.get_recent_trades(coin, limit=50) for coin in COINS}
        send_summary(summary, balances, states, trade_history)
    except Exception as e:
        logger.error("Failed to send notification: %s", e)

    state_mgr.close()

    logger.info("Execution complete: %s", {
        coin: summary["coins"][coin].get("action", "?") for coin in COINS
    })
    return summary


async def _process_coin(
    coin: str,
    exchange: BinanceClient,
    state_mgr: StateManager,
    gate_on: bool,
    closes_12h: np.ndarray,
    daily_closes: np.ndarray,
    current_price: float,
    dry_run: bool = False,
) -> dict:
    """Process a single coin — check state, evaluate signals, execute trades."""
    symbol = SYMBOLS[coin]
    result: dict[str, Any] = {"action": "HOLD", "price": current_price}

    state = state_mgr.get_state(coin)
    logger.info(
        "State %s: in_position=%s bars_held=%s entry=%.2f",
        coin, state["in_position"], state["bars_held"], state["entry_price"],
    )

    # Check actual Binance balance for stop-loss detection
    asset_balance = await exchange.get_asset_balance(coin)
    open_orders = await exchange.get_open_orders(symbol)

    # Detect stop-loss hit between runs
    if state["in_position"] and asset_balance < 0.00001 and len(open_orders) == 0:
        pnl_pct = ((current_price - state["entry_price"]) / state["entry_price"]) * 100
        logger.info("Stop-loss detected for %s. PnL ~ %.2f%%", coin, pnl_pct)

        state_mgr.log_trade(
            coin=coin, action="STOP_HIT", price=current_price,
            quantity=state["quantity"], pnl=pnl_pct,
            reason="Exchange stop-loss executed between runs",
        )
        state_mgr.clear_position(coin)
        result["action"] = "STOP_HIT_DETECTED"
        result["pnl_pct"] = round(pnl_pct, 2)
        return result

    # --- IN POSITION ---
    if state["in_position"]:
        new_bars = state["bars_held"] + 1
        state_mgr.update_state(coin, bars_held=new_bars)

        # Time exit (Layer 5)
        if should_time_exit(state["entry_price"], current_price, new_bars):
            pnl_pct = ((current_price - state["entry_price"]) / state["entry_price"]) * 100
            logger.info("Time exit %s: bars=%d return=%.2f%%", coin, new_bars, pnl_pct)

            if not dry_run:
                await exchange.cancel_all_orders(symbol)
                sell_order = await exchange.market_sell(symbol, state["quantity"])
                fill_price = float(sell_order.get("average", current_price))
            else:
                fill_price = current_price
                logger.info("[DRY RUN] Would sell %s %.6f", coin, state["quantity"])

            state_mgr.log_trade(
                coin=coin, action="TIME_EXIT", price=fill_price,
                quantity=state["quantity"], pnl=pnl_pct,
                reason=f"<+1% after {new_bars} bars ({new_bars * 12}h)",
            )
            state_mgr.clear_position(coin)
            result["action"] = "TIME_EXIT"
            result["pnl_pct"] = round(pnl_pct, 2)
            return result

        # Signal exit (Layer 2 reversal) or gate off
        exit_signal = compute_exit_signal(closes_12h, daily_closes)
        if exit_signal or not gate_on:
            pnl_pct = ((current_price - state["entry_price"]) / state["entry_price"]) * 100
            reason = "gate_off" if not gate_on else "ema_bearish"
            logger.info("Signal exit %s: reason=%s pnl=%.2f%%", coin, reason, pnl_pct)

            if not dry_run:
                await exchange.cancel_all_orders(symbol)
                sell_order = await exchange.market_sell(symbol, state["quantity"])
                fill_price = float(sell_order.get("average", current_price))
            else:
                fill_price = current_price
                logger.info("[DRY RUN] Would sell %s %.6f", coin, state["quantity"])

            state_mgr.log_trade(
                coin=coin, action="SIGNAL_EXIT", price=fill_price,
                quantity=state["quantity"], pnl=pnl_pct, reason=reason,
            )
            state_mgr.clear_position(coin)
            result["action"] = "SIGNAL_EXIT"
            result["reason"] = reason
            result["pnl_pct"] = round(pnl_pct, 2)
            return result

        # Verify stop order
        has_stop = any(
            o.get("type") in ("stop_loss_limit", "STOP_LOSS_LIMIT")
            for o in open_orders
        )
        if not has_stop and not dry_run:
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

    entry_signal = compute_entry_signal(closes_12h, daily_closes, gate_on)
    if not entry_signal:
        result["action"] = "NO_ENTRY_NO_SIGNAL"
        return result

    # Execute entry
    allocation = ALLOCATION_USDT[coin]
    usdt_balance = await exchange.get_balance("USDT")

    if usdt_balance < allocation * 0.95:
        logger.warning("Insufficient USDT for %s: have=%.2f need=%.2f", coin, usdt_balance, allocation)
        result["action"] = "NO_ENTRY_INSUFFICIENT_FUNDS"
        result["usdt_available"] = round(usdt_balance, 2)
        return result

    if dry_run:
        logger.info("[DRY RUN] Would buy %s with $%.2f USDT", coin, allocation)
        result["action"] = "ENTRY_DRY_RUN"
        result["fill_price"] = current_price
        return result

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
    stop_order = await exchange.place_stop_loss(symbol, fill_qty, stop_price, limit_price)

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
        coin=coin, action="BUY", price=fill_price,
        quantity=fill_qty, stop_price=stop_price,
        order_id=buy_order.get("id", ""),
        reason="entry signal: gate+ema+bb",
    )

    result["action"] = "ENTRY"
    result["fill_price"] = round(fill_price, 2)
    result["quantity"] = fill_qty
    result["stop_price"] = round(stop_price, 2)

    logger.info("ENTRY %s: price=%.2f qty=%.6f stop=%.2f", coin, fill_price, fill_qty, stop_price)
    return result


def main():
    parser = argparse.ArgumentParser(description="KTB Trading Bot")
    parser.add_argument("--live", action="store_true", help="Run on mainnet (default: testnet)")
    parser.add_argument("--dry-run", action="store_true", help="Compute signals but don't trade")
    args = parser.parse_args()

    testnet = not args.live
    logger.info("Starting KTB bot — %s %s",
                "MAINNET" if args.live else "TESTNET",
                "(DRY RUN)" if args.dry_run else "")

    result = asyncio.run(run(testnet=testnet, dry_run=args.dry_run))

    # Print summary to stdout for cron logs
    for coin in COINS:
        action = result.get("coins", {}).get(coin, {}).get("action", "?")
        price = result.get("coins", {}).get(coin, {}).get("price", 0)
        print(f"  {coin}: {action} @ ${price:,.2f}")


if __name__ == "__main__":
    main()

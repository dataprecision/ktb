"""Live integration tests against Binance testnet.

Exercises every trading mechanic: entry, stop-loss placement,
time exit, signal exit, stop-hit detection, state persistence.

Usage:
    python test_live.py [test_name]

    python test_live.py entry          # Force entry for BTC
    python test_live.py check          # Check current state + orders
    python test_live.py time_exit      # Force time exit
    python test_live.py signal_exit    # Force signal exit
    python test_live.py stop_test      # Entry with tight stop to test stop-hit
    python test_live.py cleanup        # Cancel all orders, clear state
    python test_live.py full           # Run all tests sequentially
"""

from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import time

import numpy as np

# Add lambda dir to path
sys.path.insert(0, ".")

from exchange import BinanceClient
from state import StateManager
from signals import compute_stop_price, compute_stop_limit_price, SYMBOLS

REGION = "ap-south-1"
COIN = "BTC"
SYMBOL = SYMBOLS[COIN]
ALLOCATION = 100.0  # Use small amount for testing


def get_secrets() -> tuple[str, str]:
    result = subprocess.run(
        ["aws", "secretsmanager", "get-secret-value",
         "--secret-id", "ktb/binance/testnet",
         "--profile", "ktb", "--region", REGION,
         "--query", "SecretString", "--output", "text"],
        capture_output=True, text=True,
    )
    secret = json.loads(result.stdout.strip())
    return secret["api_key"], secret["api_secret"]


def get_state_mgr() -> StateManager:
    return StateManager(
        state_table="ktb-state-testnet",
        trades_table="ktb-trades-testnet",
        region=REGION,
    )


async def test_check():
    """Show current state, balances, and open orders."""
    api_key, secret = get_secrets()
    exchange = BinanceClient(api_key, secret, testnet=True)
    state_mgr = get_state_mgr()

    try:
        # DynamoDB state
        state = state_mgr.get_state(COIN)
        print(f"\n=== DynamoDB State ({COIN}) ===")
        for k, v in state.items():
            print(f"  {k}: {v}")

        # Binance balance
        usdt = await exchange.get_balance("USDT")
        btc = await exchange.get_asset_balance("BTC")
        print(f"\n=== Binance Balances ===")
        print(f"  USDT: {usdt:.2f}")
        print(f"  BTC:  {btc:.8f}")

        # Open orders
        orders = await exchange.get_open_orders(SYMBOL)
        print(f"\n=== Open Orders ({SYMBOL}) ===")
        if not orders:
            print("  (none)")
        for o in orders:
            print(f"  {o['type']} {o['side']} qty={o.get('amount')} "
                  f"price={o.get('price')} stop={o.get('stopPrice')} "
                  f"id={o['id']}")

        # Ticker
        ticker = await exchange.get_ticker(SYMBOL)
        print(f"\n=== Current Price ===")
        print(f"  {SYMBOL}: {ticker['last']}")

        # Recent trades log
        trades = state_mgr.get_recent_trades(COIN, limit=5)
        print(f"\n=== Recent Trade Log ({COIN}) ===")
        if not trades:
            print("  (none)")
        for t in trades:
            print(f"  {t.get('action')} @ {t.get('price')} "
                  f"qty={t.get('quantity')} reason={t.get('reason')}")

    finally:
        await exchange.close()


async def test_entry():
    """Force a market buy + stop-loss placement."""
    api_key, secret = get_secrets()
    exchange = BinanceClient(api_key, secret, testnet=True)
    state_mgr = get_state_mgr()

    try:
        state = state_mgr.get_state(COIN)
        if state["in_position"]:
            print(f"Already in position for {COIN}. Run 'cleanup' first.")
            return

        ticker = await exchange.get_ticker(SYMBOL)
        price = float(ticker["last"])
        print(f"\n=== Forcing Entry: {COIN} ===")
        print(f"  Current price: {price:.2f}")

        # Market buy
        buy = await exchange.market_buy(SYMBOL, ALLOCATION)
        fill_price = float(buy.get("average", price))
        fill_qty = float(buy.get("filled", 0))
        print(f"  Buy filled: qty={fill_qty:.8f} @ {fill_price:.2f}")

        # Place stop-loss
        stop_price = compute_stop_price(COIN, fill_price)
        limit_price = compute_stop_limit_price(COIN, fill_price)
        print(f"  Stop price: {stop_price:.2f} (limit: {limit_price:.2f})")

        stop = await exchange.place_stop_loss(SYMBOL, fill_qty, stop_price, limit_price)
        print(f"  Stop order ID: {stop.get('id')}")

        # Update state
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        state_mgr.update_state(
            COIN,
            in_position=True,
            entry_price=fill_price,
            entry_time=now,
            stop_order_id=stop.get("id", ""),
            bars_held=0,
            quantity=fill_qty,
        )
        state_mgr.log_trade(
            coin=COIN, action="BUY", price=fill_price,
            quantity=fill_qty, stop_price=stop_price,
            order_id=buy.get("id", ""), reason="test_entry",
        )
        print(f"\n  SUCCESS: Entry complete. State saved to DynamoDB.")
        print(f"  Verify with: python test_live.py check")

    finally:
        await exchange.close()


async def test_time_exit():
    """Simulate time exit by setting bars_held=10 and selling."""
    api_key, secret = get_secrets()
    exchange = BinanceClient(api_key, secret, testnet=True)
    state_mgr = get_state_mgr()

    try:
        state = state_mgr.get_state(COIN)
        if not state["in_position"]:
            print(f"Not in position for {COIN}. Run 'entry' first.")
            return

        ticker = await exchange.get_ticker(SYMBOL)
        price = float(ticker["last"])
        pnl_pct = ((price - state["entry_price"]) / state["entry_price"]) * 100

        print(f"\n=== Forcing Time Exit: {COIN} ===")
        print(f"  Entry price: {state['entry_price']:.2f}")
        print(f"  Current price: {price:.2f}")
        print(f"  PnL: {pnl_pct:+.2f}%")

        # Cancel stop order
        cancelled = await exchange.cancel_all_orders(SYMBOL)
        print(f"  Cancelled {cancelled} order(s)")

        # Market sell
        sell = await exchange.market_sell(SYMBOL, state["quantity"])
        sell_price = float(sell.get("average", price))
        print(f"  Sell filled @ {sell_price:.2f}")

        # Update state
        state_mgr.log_trade(
            coin=COIN, action="TIME_EXIT", price=sell_price,
            quantity=state["quantity"], pnl=pnl_pct,
            reason="test: forced time exit after 10 bars",
        )
        state_mgr.clear_position(COIN)
        print(f"\n  SUCCESS: Time exit complete. Position cleared.")

    finally:
        await exchange.close()


async def test_signal_exit():
    """Simulate signal exit (EMA bearish)."""
    api_key, secret = get_secrets()
    exchange = BinanceClient(api_key, secret, testnet=True)
    state_mgr = get_state_mgr()

    try:
        state = state_mgr.get_state(COIN)
        if not state["in_position"]:
            print(f"Not in position for {COIN}. Run 'entry' first.")
            return

        ticker = await exchange.get_ticker(SYMBOL)
        price = float(ticker["last"])
        pnl_pct = ((price - state["entry_price"]) / state["entry_price"]) * 100

        print(f"\n=== Forcing Signal Exit: {COIN} ===")
        print(f"  Entry price: {state['entry_price']:.2f}")
        print(f"  Current price: {price:.2f}")
        print(f"  PnL: {pnl_pct:+.2f}%")

        cancelled = await exchange.cancel_all_orders(SYMBOL)
        print(f"  Cancelled {cancelled} order(s)")

        sell = await exchange.market_sell(SYMBOL, state["quantity"])
        sell_price = float(sell.get("average", price))
        print(f"  Sell filled @ {sell_price:.2f}")

        state_mgr.log_trade(
            coin=COIN, action="SIGNAL_EXIT", price=sell_price,
            quantity=state["quantity"], pnl=pnl_pct,
            reason="test: forced signal exit (ema_bearish)",
        )
        state_mgr.clear_position(COIN)
        print(f"\n  SUCCESS: Signal exit complete. Position cleared.")

    finally:
        await exchange.close()


async def test_stop_test():
    """Entry with a very tight stop (0.5%) to test stop-hit detection."""
    api_key, secret = get_secrets()
    exchange = BinanceClient(api_key, secret, testnet=True)
    state_mgr = get_state_mgr()

    try:
        state = state_mgr.get_state(COIN)
        if state["in_position"]:
            print(f"Already in position for {COIN}. Run 'cleanup' first.")
            return

        ticker = await exchange.get_ticker(SYMBOL)
        price = float(ticker["last"])
        print(f"\n=== Stop-Loss Test: {COIN} ===")
        print(f"  Current price: {price:.2f}")

        # Buy small amount
        buy = await exchange.market_buy(SYMBOL, ALLOCATION)
        fill_price = float(buy.get("average", price))
        fill_qty = float(buy.get("filled", 0))
        print(f"  Buy filled: qty={fill_qty:.8f} @ {fill_price:.2f}")

        # Very tight stop — 0.5% below entry (likely to get hit)
        stop_price = round(fill_price * 0.995, 2)
        limit_price = round(fill_price * 0.993, 2)
        print(f"  TIGHT stop: {stop_price:.2f} (only 0.5% below entry)")

        stop = await exchange.place_stop_loss(SYMBOL, fill_qty, stop_price, limit_price)
        print(f"  Stop order ID: {stop.get('id')}")

        from datetime import datetime, timezone
        now = datetime.now(timezone.utc).isoformat()
        state_mgr.update_state(
            COIN,
            in_position=True,
            entry_price=fill_price,
            entry_time=now,
            stop_order_id=stop.get("id", ""),
            bars_held=0,
            quantity=fill_qty,
        )
        state_mgr.log_trade(
            coin=COIN, action="BUY", price=fill_price,
            quantity=fill_qty, stop_price=stop_price,
            reason="test: tight stop (0.5%) to test stop-hit detection",
        )

        print(f"\n  Position open with tight stop.")
        print(f"  If price drops 0.5%, Binance will execute the stop.")
        print(f"  Then invoke Lambda — it should detect STOP_HIT:")
        print(f"    aws lambda invoke --function-name ktb-trading-testnet \\")
        print(f"      --payload '{{}}' --profile ktb --region {REGION} \\")
        print(f"      --cli-binary-format raw-in-base64-out /dev/stdout")

    finally:
        await exchange.close()


async def test_cleanup():
    """Cancel all orders and clear DynamoDB state."""
    api_key, secret = get_secrets()
    exchange = BinanceClient(api_key, secret, testnet=True)
    state_mgr = get_state_mgr()

    try:
        print(f"\n=== Cleanup: {COIN} ===")

        cancelled = await exchange.cancel_all_orders(SYMBOL)
        print(f"  Cancelled {cancelled} order(s)")

        state_mgr.clear_position(COIN)
        print(f"  DynamoDB state cleared")

        # Also clean ETH
        cancelled_eth = await exchange.cancel_all_orders(SYMBOLS["ETH"])
        print(f"  Cancelled {cancelled_eth} ETH order(s)")
        state_mgr.clear_position("ETH")
        print(f"  ETH state cleared")

        print(f"\n  SUCCESS: All clean.")

    finally:
        await exchange.close()


async def test_full():
    """Run full test sequence."""
    print("=" * 60)
    print("FULL INTEGRATION TEST SEQUENCE")
    print("=" * 60)

    print("\n>>> Step 1: Check initial state")
    await test_check()

    print("\n>>> Step 2: Force entry")
    await test_entry()
    await asyncio.sleep(2)

    print("\n>>> Step 3: Verify entry")
    await test_check()
    await asyncio.sleep(1)

    print("\n>>> Step 4: Time exit")
    await test_time_exit()
    await asyncio.sleep(2)

    print("\n>>> Step 5: Verify exit")
    await test_check()
    await asyncio.sleep(1)

    print("\n>>> Step 6: Entry for signal exit")
    await test_entry()
    await asyncio.sleep(2)

    print("\n>>> Step 7: Signal exit")
    await test_signal_exit()
    await asyncio.sleep(2)

    print("\n>>> Step 8: Final state")
    await test_check()

    print("\n" + "=" * 60)
    print("ALL TESTS COMPLETE")
    print("=" * 60)
    print("\nTo test stop-hit detection separately:")
    print("  python test_live.py stop_test")
    print("  (wait for price to move 0.5%)")
    print("  python test_live.py check")


TESTS = {
    "check": test_check,
    "entry": test_entry,
    "time_exit": test_time_exit,
    "signal_exit": test_signal_exit,
    "stop_test": test_stop_test,
    "cleanup": test_cleanup,
    "full": test_full,
}

if __name__ == "__main__":
    test_name = sys.argv[1] if len(sys.argv) > 1 else "check"

    if test_name not in TESTS:
        print(f"Unknown test: {test_name}")
        print(f"Available: {', '.join(TESTS.keys())}")
        sys.exit(1)

    print(f"Running: {test_name}")
    asyncio.run(TESTS[test_name]())

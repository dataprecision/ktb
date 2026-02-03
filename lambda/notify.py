"""Email notification via SNS — sends trade summary after each run."""

from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

import boto3

logger = logging.getLogger(__name__)


def send_summary(
    summary: dict,
    balances: dict,
    states: dict,
    trade_history: dict | None = None,
) -> None:
    """Format and send execution summary email via SNS.

    Args:
        summary: The full execution summary from handler._run()
        balances: {"USDT": float, "BTC": float, "ETH": float}
        states: {"BTC": state_dict, "ETH": state_dict}
        trade_history: {"BTC": [trades], "ETH": [trades]} from DynamoDB
    """
    topic_arn = os.environ.get("SNS_TOPIC_ARN", "")
    if not topic_arn:
        logger.warning("SNS_TOPIC_ARN not set — skipping notification")
        return

    region = os.environ.get("AWS_REGION", "ap-south-1")
    sns = boto3.client("sns", region_name=region)

    subject, body = _format_email(summary, balances, states, trade_history)

    try:
        sns.publish(
            TopicArn=topic_arn,
            Subject=subject[:100],  # SNS subject max 100 chars
            Message=body,
        )
        logger.info("Summary email sent")
    except Exception as e:
        logger.error("Failed to send email: %s", e)


def _format_email(
    summary: dict,
    balances: dict,
    states: dict,
    trade_history: dict | None = None,
) -> tuple[str, str]:
    """Build subject line and email body."""
    ts = summary.get("timestamp", "")
    testnet = summary.get("testnet", True)
    gate_on = summary.get("gate_on", False)
    coins = summary.get("coins", {})

    # Determine if anything interesting happened
    actions = [coins.get(c, {}).get("action", "?") for c in ["BTC", "ETH"]]
    has_trade = any(a in ("ENTRY", "SIGNAL_EXIT", "TIME_EXIT", "STOP_HIT_DETECTED") for a in actions)

    env_tag = "TESTNET" if testnet else "LIVE"

    if has_trade:
        subject = f"[KTB {env_tag}] Trade executed — {', '.join(actions)}"
    else:
        subject = f"[KTB {env_tag}] No action — Gate {'ON' if gate_on else 'OFF'}"

    # Build body
    lines = []
    lines.append(f"KTB Trading Bot — {env_tag}")
    lines.append(f"Run: {ts}")
    lines.append("=" * 50)

    # Gate status
    lines.append("")
    lines.append(f"MACRO GATE: {'ON — bullish regime' if gate_on else 'OFF — bearish/neutral'}")

    # Per-coin details
    for coin in ["BTC", "ETH"]:
        coin_data = coins.get(coin, {})
        state = states.get(coin, {})
        action = coin_data.get("action", "UNKNOWN")
        price = coin_data.get("price", 0)

        lines.append("")
        lines.append("-" * 50)
        lines.append(f"{coin}/USDT  |  Price: ${price:,.2f}")
        lines.append("-" * 50)

        # Action taken
        lines.append(f"  Action: {action}")

        if action == "ENTRY":
            lines.append(f"  Entry price: ${coin_data.get('fill_price', 0):,.2f}")
            lines.append(f"  Quantity: {coin_data.get('quantity', 0):.6f}")
            lines.append(f"  Stop-loss: ${coin_data.get('stop_price', 0):,.2f}")
            lines.append(f"  Reason: Gate ON + EMA bullish (daily+12h) + BB > 0.85")

        elif action in ("SIGNAL_EXIT", "TIME_EXIT"):
            pnl = coin_data.get("pnl_pct", 0)
            pnl_sign = "+" if pnl >= 0 else ""
            lines.append(f"  PnL: {pnl_sign}{pnl:.2f}%")
            if action == "SIGNAL_EXIT":
                reason = coin_data.get("reason", "")
                if reason == "gate_off":
                    lines.append(f"  Reason: Macro gate turned OFF")
                else:
                    lines.append(f"  Reason: EMA bearish crossover")
            else:
                lines.append(f"  Reason: Held too long with insufficient return (<+1%)")

        elif action == "STOP_HIT_DETECTED":
            pnl = coin_data.get("pnl_pct", 0)
            lines.append(f"  PnL: {pnl:.2f}%")
            lines.append(f"  Reason: Exchange stop-loss was triggered between runs")

        elif action == "HOLD":
            bars = coin_data.get("bars_held", state.get("bars_held", 0))
            entry = state.get("entry_price", 0)
            if entry > 0:
                unrealized = ((price - entry) / entry) * 100
                lines.append(f"  Unrealized PnL: {'+' if unrealized >= 0 else ''}{unrealized:.2f}%")
                lines.append(f"  Entry price: ${entry:,.2f}")
                lines.append(f"  Bars held: {bars} ({bars * 12}h)")
                lines.append(f"  Reason: Position open, no exit signals triggered")

        elif action == "NO_ENTRY_GATE_OFF":
            lines.append(f"  Reason: Macro gate is OFF — BTC trend not bullish enough")

        elif action == "NO_ENTRY_NO_SIGNAL":
            lines.append(f"  Reason: Gate ON but entry signals not met")
            lines.append(f"          (need: EMA 9>21 on daily+12h AND BB position > 0.85)")

        elif action == "NO_ENTRY_INSUFFICIENT_FUNDS":
            lines.append(f"  Reason: Not enough USDT (have: ${coin_data.get('usdt_available', 0):,.2f})")

    # Portfolio summary
    lines.append("")
    lines.append("=" * 50)
    lines.append("PORTFOLIO")
    lines.append("=" * 50)

    usdt_bal = balances.get("USDT", 0)
    btc_bal = balances.get("BTC", 0)
    eth_bal = balances.get("ETH", 0)
    btc_price = coins.get("BTC", {}).get("price", 0)
    eth_price = coins.get("ETH", {}).get("price", 0)

    btc_value = btc_bal * btc_price
    eth_value = eth_bal * eth_price
    total_value = usdt_bal + btc_value + eth_value

    lines.append(f"  USDT:  {usdt_bal:>10,.2f}")
    lines.append(f"  BTC:   {btc_bal:>10.6f}  (${btc_value:,.2f})")
    lines.append(f"  ETH:   {eth_bal:>10.6f}  (${eth_value:,.2f})")
    lines.append(f"  --------------------------------")
    lines.append(f"  Total: ${total_value:>10,.2f}")

    # Positions
    lines.append("")
    lines.append("OPEN POSITIONS")
    has_position = False
    for coin in ["BTC", "ETH"]:
        state = states.get(coin, {})
        if state.get("in_position"):
            has_position = True
            entry = state.get("entry_price", 0)
            bars = state.get("bars_held", 0)
            price = coins.get(coin, {}).get("price", 0)
            unrealized = ((price - entry) / entry) * 100 if entry > 0 else 0
            lines.append(f"  {coin}: entry=${entry:,.2f}  now=${price:,.2f}  "
                        f"pnl={'+' if unrealized >= 0 else ''}{unrealized:.2f}%  "
                        f"bars={bars}")
    if not has_position:
        lines.append("  (none)")

    # Performance summary from trade history
    if trade_history:
        lines.append("")
        lines.append("=" * 50)
        lines.append("PERFORMANCE (all-time)")
        lines.append("=" * 50)

        for coin in ["BTC", "ETH"]:
            trades = trade_history.get(coin, [])
            exits = [t for t in trades if t.get("action") in
                     ("SIGNAL_EXIT", "TIME_EXIT", "STOP_HIT")]
            if not exits:
                lines.append(f"  {coin}: No closed trades yet")
                continue

            pnls = [t.get("pnl", 0) for t in exits if t.get("pnl") is not None]
            if not pnls:
                lines.append(f"  {coin}: No PnL data")
                continue

            total_trades = len(pnls)
            winners = [p for p in pnls if p > 0]
            losers = [p for p in pnls if p <= 0]
            win_rate = len(winners) / total_trades * 100 if total_trades > 0 else 0
            total_pnl = sum(pnls)
            best = max(pnls) if pnls else 0
            worst = min(pnls) if pnls else 0

            # Max drawdown from cumulative PnL
            cumulative = []
            running = 0.0
            for p in pnls:
                running += p
                cumulative.append(running)
            peak = cumulative[0]
            max_dd = 0.0
            for val in cumulative:
                if val > peak:
                    peak = val
                dd = peak - val
                if dd > max_dd:
                    max_dd = dd

            lines.append(f"  {coin}:")
            lines.append(f"    Trades: {total_trades}  |  "
                        f"Win rate: {win_rate:.0f}%  |  "
                        f"W/L: {len(winners)}/{len(losers)}")
            lines.append(f"    Total PnL: {'+' if total_pnl >= 0 else ''}{total_pnl:.2f}%")
            lines.append(f"    Best: +{best:.2f}%  |  Worst: {worst:.2f}%")
            lines.append(f"    Max drawdown: {max_dd:.2f}%")

        # Combined
        all_pnls = []
        for coin in ["BTC", "ETH"]:
            trades = trade_history.get(coin, [])
            for t in trades:
                if t.get("action") in ("SIGNAL_EXIT", "TIME_EXIT", "STOP_HIT"):
                    pnl = t.get("pnl")
                    if pnl is not None:
                        all_pnls.append(pnl)

        if all_pnls:
            lines.append(f"  ---------")
            lines.append(f"  Combined: {len(all_pnls)} trades  |  "
                        f"Total PnL: {'+' if sum(all_pnls) >= 0 else ''}{sum(all_pnls):.2f}%")

    # Recent trade log
    if trade_history:
        lines.append("")
        lines.append("=" * 50)
        lines.append("RECENT TRADES (last 10)")
        lines.append("=" * 50)

        all_trades = []
        for coin in ["BTC", "ETH"]:
            for t in trade_history.get(coin, []):
                t["_coin"] = coin
                all_trades.append(t)

        # Sort by timestamp descending, take last 10
        all_trades.sort(key=lambda t: t.get("timestamp", ""), reverse=True)
        for t in all_trades[:10]:
            coin = t.get("_coin", "?")
            action = t.get("action", "?")
            price = t.get("price", 0)
            pnl = t.get("pnl")
            reason = t.get("reason", "")
            pnl_str = f"  pnl={'+' if pnl >= 0 else ''}{pnl:.2f}%" if pnl is not None else ""
            lines.append(f"  {coin} {action} @ ${price:,.2f}{pnl_str}")
            if reason:
                lines.append(f"       {reason}")

        if not all_trades:
            lines.append("  (none)")

    lines.append("")
    lines.append("— KTB Bot")

    return subject, "\n".join(lines)

"""Telegram notification — sends trade summary after each run.

Replaces SNS-based notify.py from Lambda deployment.

Setup:
  1. Message @BotFather on Telegram, /newbot, get the token
  2. Message your bot, then visit:
     https://api.telegram.org/bot<TOKEN>/getUpdates
     to get your chat_id
  3. Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env
"""

from __future__ import annotations

import logging
import os
from typing import Any

import httpx

logger = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org/bot{token}/sendMessage"
MAX_MSG_LEN = 4096  # Telegram message limit


def send_summary(
    summary: dict,
    balances: dict,
    states: dict,
    trade_history: dict | None = None,
) -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")

    if not token or not chat_id:
        logger.warning("TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID not set — skipping notification")
        return

    subject, body = _format_message(summary, balances, states, trade_history)

    # Add error alert if something failed
    if summary.get("error"):
        body += f"\n\n⚠️ ERROR: {summary['error']}"

    text = f"{subject}\n\n{body}"

    # Truncate if too long
    if len(text) > MAX_MSG_LEN:
        text = text[: MAX_MSG_LEN - 4] + "\n..."

    try:
        resp = httpx.post(
            TELEGRAM_API.format(token=token),
            json={
                "chat_id": chat_id,
                "text": text,
            },
            timeout=10,
        )
        if resp.status_code == 200:
            logger.info("Telegram notification sent")
        else:
            logger.error("Telegram API error %d: %s", resp.status_code, resp.text[:200])
    except Exception as e:
        logger.error("Failed to send Telegram notification: %s", e)


def _format_message(
    summary: dict,
    balances: dict,
    states: dict,
    trade_history: dict | None = None,
) -> tuple[str, str]:
    ts = summary.get("timestamp", "")
    testnet = summary.get("testnet", True)
    gate_on = summary.get("gate_on", False)
    coins = summary.get("coins", {})

    actions = [coins.get(c, {}).get("action", "?") for c in ["BTC", "ETH"]]
    has_trade = any(
        a in ("ENTRY", "SIGNAL_EXIT", "TIME_EXIT", "STOP_HIT_DETECTED") for a in actions
    )

    env_tag = "TEST" if testnet else "LIVE"

    if has_trade:
        subject = f"KTB {env_tag} | Trade: {', '.join(actions)}"
    else:
        subject = f"KTB {env_tag} | Gate {'ON' if gate_on else 'OFF'} — No action"

    lines = []
    lines.append(f"Run: {ts}")
    lines.append(f"Gate: {'ON' if gate_on else 'OFF'}")
    lines.append("")

    for coin in ["BTC", "ETH"]:
        coin_data = coins.get(coin, {})
        state = states.get(coin, {})
        action = coin_data.get("action", "?")
        price = coin_data.get("price", 0)

        lines.append(f"--- {coin}/USDT ${price:,.2f} ---")
        lines.append(f"  {action}")

        if action == "ENTRY":
            lines.append(f"  Entry: ${coin_data.get('fill_price', 0):,.2f}")
            lines.append(f"  Stop:  ${coin_data.get('stop_price', 0):,.2f}")
        elif action in ("SIGNAL_EXIT", "TIME_EXIT", "STOP_HIT_DETECTED"):
            pnl = coin_data.get("pnl_pct", 0)
            lines.append(f"  PnL: {'+' if pnl >= 0 else ''}{pnl:.2f}%")
        elif action == "HOLD" and state.get("in_position"):
            entry = state.get("entry_price", 0)
            if entry > 0:
                unrealized = ((price - entry) / entry) * 100
                lines.append(f"  Unrealized: {'+' if unrealized >= 0 else ''}{unrealized:.2f}%")
                lines.append(f"  Bars: {state.get('bars_held', 0)}")
        lines.append("")

    # Portfolio
    usdt = balances.get("USDT", 0)
    btc_bal = balances.get("BTC", 0)
    eth_bal = balances.get("ETH", 0)
    btc_price = coins.get("BTC", {}).get("price", 0)
    eth_price = coins.get("ETH", {}).get("price", 0)
    total = usdt + btc_bal * btc_price + eth_bal * eth_price

    lines.append(f"Portfolio: ${total:,.2f}")
    lines.append(f"  USDT: {usdt:,.2f}")
    if btc_bal > 0.00001:
        lines.append(f"  BTC:  {btc_bal:.6f} (${btc_bal * btc_price:,.2f})")
    if eth_bal > 0.00001:
        lines.append(f"  ETH:  {eth_bal:.6f} (${eth_bal * eth_price:,.2f})")

    return subject, "\n".join(lines)

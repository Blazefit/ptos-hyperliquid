"""
PTOS TradingView Webhook → Hyperliquid Execution Handler
Vercel serverless Python function.

Receives PTOS signals from TradingView alerts and routes them
to the Hyperliquid dashboard API for execution.

TradingView alert body (from PTOS indicator):
{
  "symbol": "BTC",        # BTC, ETH, SOL
  "action": "BUY",        # BUY, SELL, CLOSE
  "size_usd": 50,         # optional — defaults to dashboard config (~8% equity)
  "timeframe": "4H",      # optional — for logging
  "atr": 2.30,            # optional — for logging/risk sizing
  "pair": "BTCUSDT.3L"   # optional — for logging (PTOS pair being traded)
}

Signal flow:
  TradingView PTOS alert → This webhook → Dashboard API → Hyperliquid SDK

Architecture:
  - Vercel serverless function (deployed at vercel-webhook-delta.vercel.app)
  - Dashboard runs on Tailscale at 100.94.160.75:8181
  - Dashboard calls Hyperliquid SDK (market_open / market_close)
"""

import hmac
import json
import os
import logging
import requests
from datetime import datetime, timezone

logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
DASHBOARD_URL = os.environ.get("DASHBOARD_URL", "http://100.94.160.75:8181")
DASHBOARD_USER = os.environ.get("DASHBOARD_USER", "admin")
DASHBOARD_PASS = os.environ.get("DASHBOARD_PASS", "")
DISCORD_WEBHOOK_ID = os.environ.get("DISCORD_WEBHOOK_ID", "")
DISCORD_WEBHOOK_TOKEN = os.environ.get("DISCORD_WEBHOOK_TOKEN", "")
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "")  # REQUIRED shared secret — auth fails closed if unset

VALID_SYMBOLS = {"BTC", "ETH", "SOL"}
VALID_ACTIONS = {"BUY", "SELL", "CLOSE"}

# ---------------------------------------------------------------------------
# Discord notifications
# ---------------------------------------------------------------------------

def send_discord(content: str) -> None:
    if not DISCORD_WEBHOOK_ID or not DISCORD_WEBHOOK_TOKEN:
        log.warning("Discord webhook not configured")
        return
    try:
        url = f"https://discord.com/api/webhooks/{DISCORD_WEBHOOK_ID}/{DISCORD_WEBHOOK_TOKEN}"
        requests.post(url, json={"content": content}, timeout=10)
    except Exception as e:
        log.error(f"Discord notification failed: {e}")


# ---------------------------------------------------------------------------
# Signal parsing
# ---------------------------------------------------------------------------

def parse_signal(body: dict) -> dict:
    """Parse and validate incoming TradingView PTOS alert."""
    symbol = body.get("symbol", "").upper()
    action = body.get("action", "").upper()

    if symbol not in VALID_SYMBOLS:
        raise ValueError(f"Invalid symbol: {symbol}. Must be one of {VALID_SYMBOLS}")
    if action not in VALID_ACTIONS:
        raise ValueError(f"Invalid action: {action}. Must be one of {VALID_ACTIONS}")

    return {
        "symbol": symbol,
        "action": action,
        "size_usd": body.get("size_usd"),
        "timeframe": body.get("timeframe", "unknown"),
        "atr": body.get("atr"),
        "pair": body.get("pair", ""),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# Execution — routes to dashboard API
# ---------------------------------------------------------------------------

def execute_signal(signal: dict) -> dict:
    """
    Route PTOS signal to the Hyperliquid dashboard API.

    BUY  → open_position (side=long)
    SELL → open_position (side=short)
    CLOSE → close_position
    """
    auth = (DASHBOARD_USER, DASHBOARD_PASS) if DASHBOARD_PASS else None
    action = signal["action"]
    symbol = signal["symbol"]

    if action == "CLOSE":
        # Close any open position for this symbol
        payload = {"coin": symbol}
        resp = requests.post(
            f"{DASHBOARD_URL}/api/close_position",
            data=payload,
            auth=auth,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()

    else:
        # BUY or SELL → open a position
        side = "long" if action == "BUY" else "short"
        payload = {
            "coin": symbol,
            "side": side,
        }
        if signal.get("size_usd"):
            payload["size_usd"] = str(signal["size_usd"])

        resp = requests.post(
            f"{DASHBOARD_URL}/api/open_position",
            data=payload,
            auth=auth,
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json()


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def format_result(signal: dict, result: dict) -> str:
    action = signal["action"]
    sym = signal["symbol"]
    tf = signal.get("timeframe", "?")
    pair = signal.get("pair", "")
    pair_str = f" ({pair})" if pair else ""

    if action == "CLOSE":
        if result.get("ok"):
            return (
                f"🔴 **PTOS CLOSE**\n"
                f"**Symbol:** {sym}{pair_str}\n"
                f"**Timeframe:** {tf}\n"
                f"**Result:** Position closed"
            )
        else:
            return (
                f"❌ **PTOS CLOSE FAILED**\n"
                f"**Symbol:** {sym}\n"
                f"**Error:** {result.get('error', 'Unknown')}"
            )

    direction = "LONG 🟢" if action == "BUY" else "SHORT 🔴"
    size = signal.get("size_usd", "default (~8% equity)")

    if result.get("ok"):
        price = result.get("price", "?")
        coins = result.get("size_coins", "?")
        fills = str(result.get("result", ""))[:100]
        return (
            f"📊 **PTOS Signal Executed**\n"
            f"**Action:** {direction}\n"
            f"**Symbol:** {sym}{pair_str}\n"
            f"**Size:** ${size} (~{coins} {sym})\n"
            f"**Price:** ${price}\n"
            f"**Timeframe:** {tf}\n"
            f"**Fill:** {fills}"
        )
    else:
        error = result.get("error", "Unknown")
        return (
            f"❌ **PTOS Signal FAILED**\n"
            f"**Action:** {direction}\n"
            f"**Symbol:** {sym}\n"
            f"**Error:** {error}"
        )


# ---------------------------------------------------------------------------
# Vercel handler
# ---------------------------------------------------------------------------

def handle(event, context):
    """Vercel Python HTTP function handler."""
    # Parse body
    try:
        if event.get("body"):
            if isinstance(event["body"], str):
                body = json.loads(event["body"])
            else:
                body = event["body"]
        else:
            body = {}
    except Exception as e:
        log.error(f"Failed to parse body: {e}")
        return {"statusCode": 400, "body": json.dumps({"ok": False, "error": "Invalid JSON"})}

    log.info("PTOS webhook received")

    # Verify shared secret — FAIL CLOSED.
    # This endpoint executes live trades, so authentication is mandatory.
    # If WEBHOOK_SECRET is not configured on the server, reject every request
    # rather than silently allowing unauthenticated trade execution.
    if not WEBHOOK_SECRET:
        log.error("WEBHOOK_SECRET is not configured; rejecting request (fail closed)")
        return {"statusCode": 503, "body": json.dumps({"ok": False, "error": "Webhook auth not configured"})}

    provided_secret = body.get("secret", "")
    if not isinstance(provided_secret, str) or not hmac.compare_digest(provided_secret, WEBHOOK_SECRET):
        return {"statusCode": 403, "body": json.dumps({"ok": False, "error": "Invalid secret"})}

    # Parse signal
    try:
        signal = parse_signal(body)
    except ValueError as e:
        log.error(f"Invalid signal: {e}")
        return {"statusCode": 400, "body": json.dumps({"ok": False, "error": str(e)})}

    # Execute
    try:
        result = execute_signal(signal)
    except Exception as e:
        log.error(f"Execution error: {e}")
        send_discord(
            f"❌ **PTOS Webhook Error**\n"
            f"{signal['action']} {signal['symbol']}\n"
            f"TF: {signal.get('timeframe', '?')}\n"
            f"Error: {str(e)}"
        )
        return {"statusCode": 500, "body": json.dumps({"ok": False, "error": str(e)})}

    # Notify Discord
    msg = format_result(signal, result)
    send_discord(msg)

    return {
        "statusCode": 200 if result.get("ok") else 400,
        "body": json.dumps(result),
    }


# Vercel top-level export
app = handle

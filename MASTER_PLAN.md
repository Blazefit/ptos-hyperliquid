# PTOS → Hyperliquid: Master Plan

## Overview

Automated trading pipeline that takes PTOS (Optimized Trend) signals from TradingView and executes them as perp positions on Hyperliquid. This is a **short-term (5min–1H) trading strategy** for crypto assets.

---

## Architecture

```
┌──────────────┐     HTTPS POST      ┌──────────────────────┐     HTTP POST      ┌─────────────────┐
│  TradingView │ ──────────────────► │  Vercel Webhook      │ ─────────────────► │  Dashboard API  │
│  PTOS Alert  │  vercel-webhook-    │  tv_webhook.py       │  100.94.160.75     │  :8181          │
│  (indicator) │  delta.vercel.app   │                      │  (Tailscale)       │  (gunicorn)     │
└──────────────┘                     └──────────────────────┘                     └────────┬────────┘
                                                                                          │
                                                                                          │ SDK
                                                                                          ▼
                                                                              ┌─────────────────┐
                                                                              │  Hyperliquid    │
                                                                              │  (perp DEX)     │
                                                                              └─────────────────┘
```

### Components

| Component | Location | Purpose |
|---|---|---|
| **TradingView** | Cloud | PTOS indicator fires BUY/SELL/CLOSE alerts |
| **Vercel webhook** | `vercel-webhook-delta.vercel.app/api/tv_webhook` | Receives TV alerts, validates, routes to dashboard |
| **Dashboard API** | `100.94.160.75:8181` (Tailscale) | Flask/gunicorn app that calls Hyperliquid SDK |
| **Hyperliquid** | L1 perp DEX | Executes market orders (BTC, ETH, SOL perps) |
| **Discord** | Webhook | Trade notifications to Jason |

---

## PTOS Signal Logic

### What is PTOS?

PTOS is a proprietary TradingView indicator from InvestAnswers. It's designed specifically for **inversely-correlated pairs** (e.g., TSLL/TSLQ, MSTX/SMST, SOL3L/SOL3S).

**Core signal: Trend flip detection**
- `BUY` = trend color changes from red → green (bear → bull)
- `SELL` = trend color changes from green → red (bull → bear)
- `CLOSE` = opposite signal fires (exit current position)

### Timeframe Framework

| Timeframe | Wait for confirmation | Use case |
|---|---|---|
| 5m / 15m | 3-5 bars | Active scalping, fast entries |
| 1H | 3-6 bars | Session trading |
| **4H** (default) | **4-8 bars** | **Sweet spot — fewer signals, higher quality** |

**Best practice (from forum research):**
- Use 4H as the **primary signal** (trend direction)
- Use 15m or 1H for **entry timing** (confirmation)
- This reduces false signals from lower timeframes while catching moves early

### Community-Validated Settings

Source: InvestAnswers forum archive (16,718 posts scraped from community.investanswers.io)

- **CipherSniper**: "15m with PTOS, IADSS on 5m for trailing stops. Made 10.9% in one day on TSLQ."
- **Championne**: "SOL3L/SOL3S on 4H, 78% backtest win rate, first perp up 11%"
- **Mr.Dip**: "Larger timeframes = fewer signals and more quality. Smaller timeframes quickly lend themselves to overtrading."

---

## Assets

### Live on Hyperliquid (what we trade)

| Asset | HL Perp | Decimals | Notes |
|---|---|---|---|
| **BTC** | BTC perp | 5 | Highest liquidity |
| **ETH** | ETH perp | 4 | Second highest liquidity |
| **SOL** | SOL perp | 2 | Community's favorite for PTOS |

### NOT available on HL (do not route here)

- NVDL/NVDS — leveraged ETFs, exchange-listed only
- TSLL/TSLQ — leveraged ETFs, exchange-listed only
- MSTX/SMST — leveraged ETFs, exchange-listed only
- SOL3L/SOL3S — these are Bybit/Gate leveraged tokens, NOT on HL

---

## TradingView Alert Setup

### Alert message format (JSON)

```json
{
  "symbol": "{{ticker}}",
  "action": "{{strategy.order.action}}",
  "size_usd": 50,
  "timeframe": "{{interval}}",
  "atr": "{{plot_atr}}",
  "pair": "BTCUSDT.P"
}
```

### Simplified (minimal) format

```json
{
  "symbol": "BTC",
  "action": "BUY"
}
```

### Where to point the alert

**Webhook URL:** `https://vercel-webhook-delta.vercel.app/api/tv_webhook`

---

## Webhook → Execution Flow

### 1. Webhook receives PTOS alert

```python
# tv_webhook.py parses:
symbol = "BTC"      # validated against {BTC, ETH, SOL}
action = "BUY"       # validated against {BUY, SELL, CLOSE}
```

### 2. Route to dashboard API

| PTOS Action | Dashboard Endpoint | Parameters |
|---|---|---|
| `BUY` | `POST /api/open_position` | `coin=BTC, side=long, size_usd=50` |
| `SELL` | `POST /api/open_position` | `coin=BTC, side=short, size_usd=50` |
| `CLOSE` | `POST /api/close_position` | `coin=BTC` |

### 3. Dashboard executes on Hyperliquid

```python
# dashboard.py (already running at :8181)
ex.market_open(coin, is_buy, size_coins)
# or
ex.market_close(coin)
```

Uses the `hyperliquid` Python SDK:
- `Exchange.market_open(coin, is_buy, size)` — opens a perp position
- `Exchange.market_close(coin)` — closes any open position
- Position sizing: `size_coins = size_usd / mid_price`

### 4. Discord notification

Every trade gets posted to Discord with:
- Action (BUY/SELL/CLOSE)
- Symbol, size, price
- Timeframe
- Fill details or error message

---

## Existing Infrastructure (reference for the implementing LLM)

### Signal Trader Daemon
**Path:** `/home/daneelbrain/projects/core/signal-trader-daemon/`

Polls Supabase for signals, executes on HL. Uses the same `HyperliquidExecutor` pattern.
Key files: `daemon.py`, `hl_executor.py`, `config.py`

### Auto-Research Trading Dashboard
**Path:** `/home/daneelbrain/auto-researchtrading/`

Running on port 8181 (gunicorn). Has `/api/open_position` and `/api/close_position` endpoints.
Key file: `dashboard.py` (lines 349-400)

### Hyperliquid Strategy (Exp18)
**Path:** `/home/daneelbrain/projects/trading/hyperliquid-strategy/`

Full live trader with `live_trader.py`, `strategy.py`, `hl_utils.py`. The production trading system.

### Vercel Webhook (current)
**Path:** `/home/daneelbrain/vercel-webhook/`

Current webhook at `vercel-webhook-delta.vercel.app`. Only handles `long/short` — needs the PTOS `BUY/SELL/CLOSE` update.

---

## Risk Management

### Kill Switch
- Dashboard has a kill switch that auto-closes all positions if equity drops below threshold
- Configurable via Supabase `bot_state` table
- Default: 20% drawdown triggers full close

### Position Sizing
- Default: ~8% of equity per position (from dashboard config)
- Can override via `size_usd` in webhook payload
- Leverage: 3x (from signal-trader config)
- SZ decimals: BTC=5, ETH=4, SOL=2

### Max Positions
- Currently 1 position per asset at a time
- PTOS is a flip strategy — SELL closes long and opens short, BUY closes short and opens long

---

## Deployment Checklist

### 1. Update Vercel webhook
```bash
cd /home/daneelbrain/projects/ptos-hyperliquid
vercel --prod
```

### 2. Configure TradingView
- Add PTOS indicator to BTC, ETH, SOL charts
- Set up alerts with JSON payload pointing to webhook URL
- Use 4H timeframe for signal, 15m for confirmation

### 3. Environment variables (Vercel)
```
DASHBOARD_URL=http://100.94.160.75:8181
DASHBOARD_USER=admin
DASHBOARD_PASS=<check existing vercel env>
DISCORD_WEBHOOK_ID=<check existing vercel env>
DISCORD_WEBHOOK_TOKEN=<check existing vercel env>
WEBHOOK_SECRET=<REQUIRED long random shared secret>
```

> **WEBHOOK_SECRET is mandatory.** This endpoint executes live trades, so the
> webhook fails closed: if `WEBHOOK_SECRET` is unset on the server, every request
> is rejected with HTTP 503. TradingView alerts must include the same value in the
> JSON body as `"secret": "<value>"`. Generate one with
> `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
> See `.env.example` for the full variable list.

### 4. Verify
- Send test alert from TradingView
- Check Discord for notification
- Verify position opened on Hyperliquid

---

## Forum Research Sources

All strategy insights sourced from `investanswers.db` (16,718 posts):
- `00_Favorites/CipherSniper/` — most active PTOS trader
- `00_Favorites/Mr.Dip/` — PTOS best practices, timeframe guidance
- `00_Favorites/InvestAnswers/` — official guidance from James
- `01_Threads_by_Category/general/ptos-*` — PTOS-specific threads
- `03_Summaries/` — consolidated strategy summaries

Key threads:
- `ptos-iadss-with-sol-perps-3x-leverage-on-5m-71060` — SOL perps on Jupiter
- `ptos-iadss-best-practices-71829` — combining PTOS with IADSS
- `short-term-scalping-day-trading-on-ptos-ia-tools-71366` — CipherSniper's scalping setup
- `ptos-entry-exit-process-72105` — entry/exit framework
- `ptos-timesfames-and-other-questions-72049` — timeframe guidance

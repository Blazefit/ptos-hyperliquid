# PTOS → Hyperliquid

Automated PTOS (Optimized Trend) signal execution on Hyperliquid perps.

## Quick Start

1. Read [MASTER_PLAN.md](./MASTER_PLAN.md) for full architecture and strategy
2. Deploy webhook: `vercel --prod`
3. Configure TradingView alerts to POST to the webhook URL

## Signal Flow

```
TradingView PTOS Alert → Vercel Webhook → Dashboard API (:8181) → Hyperliquid
```

## Files

| File | Purpose |
|---|---|
| `api/tv_webhook.py` | Vercel serverless function — receives TV alerts, routes to dashboard |
| `vercel.json` | Vercel deployment config |
| `MASTER_PLAN.md` | Full execution plan, architecture, forum research |
| `ARCHITECTURE.md` | This file |

## TradingView Alert Format

```json
{
  "symbol": "BTC",
  "action": "BUY",
  "size_usd": 50,
  "timeframe": "4H"
}
```

- `symbol`: BTC, ETH, or SOL
- `action`: BUY (open long), SELL (open short), CLOSE (exit)
- `size_usd`: optional, defaults to dashboard config (~8% equity)
- `timeframe`: optional, for logging

## Assets

Only **BTC**, **ETH**, **SOL** perps on Hyperliquid. Leveraged tokens (NVDL, TSLL, MSTX, SOL3L) are NOT on HL.

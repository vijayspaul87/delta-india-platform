# Phase 3 acceptance: trading on demo.delta.exchange

PLAN.md §12, Phase 3: place, modify, cancel and close on testnet via a CLI; a double-submit
sends one order; over-limit orders are rejected with a reason; the dead-man switch cancels
orders when the connection is cut.

Start this **after Phase 2 has passed** (`bash scripts/local.sh report 24` ends in
`PHASE 2 DATA CHECK: PASS`). None of these steps restart the market data agent.

## What runs

```
 trade CLI ──intent──▶ Risk agent ──approved──▶ Execution agent ──▶ Delta (demo)
 (no keys)            (no keys, limits,         (trade key only,          │
                       kill switch)              idempotent, dead-man)    │
                                                                          ▼
 Market Data agent (read key) ── private WS ──▶ Reconciliation agent (read key)
                                                (DB vs exchange every 5 s)
```

| Service | Keys it receives | Job |
|---|---|---|
| market_data | read | feeds, candles, private order/position/fill stream |
| risk | none | approves or rejects every intent, with a reason |
| execution | **trade** | the only process that can place, change or cancel orders |
| reconciliation | read | compares DB and exchange, flags `external` orders, auto-kill on persistent mismatch |

Docker compose blanks the keys a service must not have, so the trade key exists only inside
the execution container.

## 0. Prerequisites

- `.env` has `DELTA_TRADE_API_KEY` / `DELTA_TRADE_API_SECRET` for a **demo** key with trading
  permission, whitelisted for your current IP (Indian IP). Withdrawal permission must be off.
- Your demo account has some USD balance (demo.delta.exchange gives test funds).
- `bash scripts/local.sh status` shows market_data healthy (mark prices are needed: Risk
  rejects orders when the mark price is missing or older than 30 s).

## 1. Start the trading agents

```bash
bash scripts/local.sh trading-up
```

```bash
bash scripts/local.sh status
```

Expect health for `risk`, `execution` (with `"deadman_registered": true`) and
`reconciliation` (`"mismatch_streak": 0`). If `deadman_registered` is false, send me
`bash scripts/local.sh logs execution`.

Check where BTCUSD is trading (demo.delta.exchange, or the `ticker` in market_data logs),
and use limit prices **well away** from it in step 2 so the order rests, but within 5% of
the mark price (the fat-finger band).

## 2. Place, modify, cancel, close

Replace `P` with a price about 2% below the current BTCUSD mark price. A **buy** limit at or
above the market fills immediately (like a market order); to rest on the book it must be
below. Get the mark price and P with:

```bash
curl -s https://cdn-ind.testnet.deltaex.org/v2/tickers/BTCUSD | python3 -c "import json,sys; t=json.load(sys.stdin)['result']; m=float(t['mark_price']); print('mark', m, '| P =', round(m*0.98, 1), '| P2 =', round(m*0.985, 1))"
```

```bash
bash scripts/local.sh trade place BTCUSD buy 1 --limit P
```

Expect `status: done` and an order id. It also appears on demo.delta.exchange under Open Orders.

```bash
bash scripts/local.sh trade status
```

Modify it (use the order id printed above, and a price a little different from `P`):

```bash
bash scripts/local.sh trade modify BTCUSD ORDER_ID --price P2
```

```bash
bash scripts/local.sh trade cancel BTCUSD ORDER_ID
```

Open and close a tiny position (1 contract of BTCUSD = 0.001 BTC):

```bash
bash scripts/local.sh trade place BTCUSD buy 1 --market
```

```bash
bash scripts/local.sh trade close BTCUSD
```

Optional: a stop order and a bracket order:

```bash
bash scripts/local.sh trade place BTCUSD buy 1 --stop S --limit S2
```

```bash
bash scripts/local.sh trade place BTCUSD buy 1 --limit P --sl SL --tp TP
```

## 3. Double-submit sends one order

Run the same command twice with the same `--key`:

```bash
bash scripts/local.sh trade --key test-dup-1 place BTCUSD buy 1 --limit P
```

```bash
bash scripts/local.sh trade --key test-dup-1 place BTCUSD buy 1 --limit P
```

The second run prints `idempotency key 'test-dup-1' already used` and shows the **same**
intent. demo.delta.exchange shows one new order, not two. Cancel it afterwards with
`trade cancel-all BTCUSD`.

## 4. Over-limit orders are rejected with a reason

```bash
bash scripts/local.sh trade place BTCUSD buy 1000 --limit P
```

Expect `status: rejected` and a reason naming `max_order_size` and `max_order_notional`.
Nothing reaches the exchange.

```bash
bash scripts/local.sh trade limits
```

shows the current limits (testnet defaults are deliberately small). To change one:
`trade limits set max_order_size 50` (audited).

## 5. Dead-man switch cancels orders when the connection is cut

1. Place a resting order (step 2) and confirm it is open on demo.delta.exchange.
2. Cut the connection: `bash scripts/local.sh trading-down` (stops only the trading agents),
   or turn Wi-Fi off (this also interrupts the market data feed; avoid during a 24 h run).
3. Wait about 45 seconds (TTL 30 s plus margin).
4. Turn Wi-Fi back on. Look at demo.delta.exchange → Open Orders: the order is **cancelled**
   by Delta, because the Execution agent stopped acknowledging its heartbeat.

If you used `trading-down`, start again with `trading-up`.

## 6. Kill switch (also part of Phase 3)

With a resting order and a small position open:

```bash
bash scripts/local.sh kill
```

All orders are cancelled and positions closed with reduce-only market orders. New orders are
rejected (`kill_switch`) until you release it:

```bash
bash scripts/local.sh trade unkill
```

## 7. Send me

- the output of `bash scripts/local.sh trade intents -n 30`
- the output of `bash scripts/local.sh status`
- anything that did not behave as described above

## Known limits of this phase

- Mark prices come from the market data agent, which tracks `MD_SYMBOLS` (BTCUSD, ETHUSD by
  default). Orders in other symbols are rejected (`mark_price: missing`) until the symbol is
  added there.
- The daily-loss limit uses wallet `balance` plus unrealized PnL of open positions, in
  `pnl_asset` (USD by default). Until the reconciliation agent has written its first wallet
  snapshot (a few seconds after start), new orders are rejected with `equity unknown`.
- Run a single Risk agent: it serializes decisions so that two quick intents cannot both fit
  under the same limit.
- Stopping the execution agent leaves Delta's heartbeat running out on purpose: resting orders
  are cancelled after the TTL. Nothing rests on the book unattended.

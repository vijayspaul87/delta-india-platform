# TradingView alerts → orders (webhooks)

A TradingView alert can place, close or cancel an order on this platform. The path is the same
as every other order:

```
TradingView alert ──HTTPS──▶ Cloudflare (bypass for TradingView IPs only) ──▶ Tunnel ──▶ api
   POST /inbound/tradingview/<id>   {"secret": ..., "action": "buy", ...}
                                              │ checks: source IP, secret, symbol, size, rate
                                              ▼
                                   order intent (origin webhook:<name>) ──▶ Risk ──▶ Execution ──▶ Delta
```

Nothing here skips Risk: limits and the kill switch apply to webhook orders exactly as to
manual ones. Testnet only, as everything else until Phase 6 is signed off.

## What protects it

TradingView cannot log in, send custom headers or sign its requests. So each webhook has:

| Guard | Where |
|---|---|
| Only TradingView's four IP addresses | Cloudflare Access bypass rule, and again in the API (`WEBHOOK_ALLOWED_IPS`) |
| An unguessable id in the URL | `/inbound/tradingview/<id>` |
| A secret inside the alert message | stored only as a hash; shown to you once |
| Symbols it may trade, max size per order | set when you create it (needs your code or passkey) |
| At most 10 orders a minute per webhook | `WEBHOOK_RATE_PER_MIN` |
| **Max position** per webhook: a buy/sell that would take the position past it is refused (counts the position, resting orders and orders still in flight) | webhook settings (default = max size) |
| **Cooldown** between accepted entries (default 60 s); closes and cancels are never blocked | webhook settings |
| The same alert twice = one order | the `id` field in the message |
| Everything recorded | Settings → TradingView webhooks → Log; audit log; alerts when something is refused |

Webhook orders never ask for a code (TradingView can't answer one), which is why each webhook
has its own size cap. Keep it small. Turning a webhook off never needs a code.

## What you need

- A TradingView plan that offers webhook alerts (check yours), and **two-factor authentication turned on
  in TradingView** (TradingView requires 2FA for webhook alerts).
- The Cloudflare Tunnel from docs/archive/phase4-acceptance.md step 6. TradingView can't reach
  `http://localhost`: webhooks only work through `https://trade.<your-domain>`. TradingView
  only calls ports 80/443 and IPv4, which the tunnel gives you.
- In `.env`: `API_TRUST_CF_IP_HEADER=true` (so the API sees TradingView's real IP).

## 1. Let TradingView (and only TradingView) past Cloudflare Access

Your Access application asks every visitor for your email. TradingView can't do that, so add
a second, more specific Access application for the webhook path only. Cloudflare applies the
most specific path's rules.

In Cloudflare: *Zero Trust → Access → Applications → Add an application → Self-hosted*:

1. Name: `trade-webhooks`. Domain: `trade.<your-domain>`, **path** `inbound/tradingview`.
2. Add a policy: action **Bypass**; *Include* → *IP ranges* →
   `52.89.214.238/32`, `34.212.75.30/32`, `54.218.53.128/32`, `52.32.178.7/32`.
3. Save. Leave your main application (whole domain, your email only) as it is.

Check from your phone on mobile data (not TradingView's IP): opening
`https://trade.<your-domain>/inbound/tradingview/x` should show the Cloudflare login page,
not the app. Everything else on the domain still asks for your email.

## 2. Make the webhook (gets you the URL)

Open the app → **Settings → TradingView webhooks** → *New webhook*:

- Name, e.g. `tv-btc-trend` (orders show origin `webhook:tv-btc-trend`).
- Symbols it may trade (tick BTCUSD and/or ETHUSD).
- Max size per order in **Delta contracts** (the trade ticket shows the contract size, e.g.
  "contracts × 0.001" for BTCUSD).
- *Create webhook*, then confirm with your code or passkey.

A box shows the **Webhook URL** and the **Message**. The secret is inside the message and is
shown only this once: copy both now. (Lost it? *New secret* makes another; the old one stops
working.)

## 3. Make the TradingView alert

On the chart: *Alert* (clock icon) → pick your condition or strategy → **Message**: paste the
message from step 2 → **Notifications** tab: tick **Webhook URL**, paste the URL → *Create*.

The message is JSON. Fields:

| Field | Required | Meaning |
|---|---|---|
| `secret` | yes | from step 2; never share it |
| `symbol` | yes | Delta symbol, e.g. `BTCUSD` (not TradingView's ticker name) |
| `action` | yes | `buy`, `sell`, `close` (closes the position), `cancel` (cancels open orders on the symbol), `long`/`short` (hold this position: the app sends only what is missing, closing the other side first), `exit_long`/`exit_short` (close only a position on that side) or `ping` (delivery test, trades nothing) |
| `size` | buy/sell | Delta contracts, whole number, at most the webhook's max size |
| `type` | no | `market` (default) or `limit` |
| `price` | limit only | limit price |
| `reduce_only` | no | `true` to only reduce a position |
| `stop_loss`, `take_profit` | no | bracket prices attached to the order |
| `percent` | close only | how much of the position to close (default 100) |
| `id` | recommended | makes repeats harmless: the same id never makes a second order |

Any other field is refused (a typo like `qty` fails instead of being ignored).

Example for a **strategy** alert (TradingView fills in `{{...}}` when it fires):

```json
{
  "secret": "<from step 2>",
  "symbol": "BTCUSD",
  "action": "{{strategy.order.action}}",
  "size": 1,
  "type": "market",
  "id": "{{strategy.order.id}}-{{timenow}}"
}
```

`{{strategy.order.action}}` becomes `buy` or `sell`. Two cautions:

- An **exit** in a TradingView strategy also arrives as `buy`/`sell` (selling to exit a
  long), so with the message above it would open a short instead of closing. For exits, set
  `alert_message` on your `strategy.exit`/`strategy.close` calls to a full message with
  `"action": "close"`, and use `{{strategy.order.alert_message}}` as the alert's message.
- Keep `size` a fixed number of Delta contracts. TradingView's
  `{{strategy.order.contracts}}` is in TradingView's units, not Delta's, so it would be wrong
  or refused.

Example for a plain (indicator) alert that closes the BTC position:

```json
{"secret": "<from step 2>", "symbol": "BTCUSD", "action": "close", "id": "close-{{timenow}}"}
```

**Alert frequency:** for a plain (indicator) alert choose **Once Per Bar Close** in
TradingView. "Once Per Minute" or "Every time" keeps re-sending while the condition holds;
the max position and cooldown now refuse the repeats (you will see them as *refused* in the
Log), but it is cleaner not to send them. The Pine webhook script already sends at most one
message per bar close.

### Recommended: one alert per signal (alertcondition), with target actions

Alerts built on a script's `alert()` calls ("Any alert() function call") did not fire on the
owner's TradingView account while price alerts and `alertcondition()` alerts did. The
reliable setup is one alert per signal using the indicator's existing conditions, with the
message typed into the alert, and **target actions** so the app works out the order:

| Alert condition (indicator) | Message |
|---|---|
| Open Long ▲ (filtered, pulse) | `{"secret":"…","symbol":"BTCUSD","action":"long","size":1,"id":"{{ticker}}-{{time}}-long"}` |
| Open Short ▼ (filtered, pulse) | `{"secret":"…","symbol":"BTCUSD","action":"short","size":1,"id":"{{ticker}}-{{time}}-short"}` |
| TP Long at Bearish OB | `{"secret":"…","symbol":"BTCUSD","action":"exit_long","id":"{{ticker}}-{{time}}-xl"}` |
| TP Short at Bullish OB | `{"secret":"…","symbol":"BTCUSD","action":"exit_short","id":"{{ticker}}-{{time}}-xs"}` |

The script itself is in the repo: [`docs/tradingview/delta-btc.pine`](tradingview/delta-btc.pine)
(paste it into the Pine Editor). Its exit alerts fire **once per trade**: only after a
"go LONG" / "go SHORT" alert and only on the first bar of the order-block stall (the chart's
TP marks still show every stall). Older versions re-sent `exit_long` every bar while price
sat in the zone; the app ignored those ("nothing to do: not long") but they filled the log.

**Automatic stop-loss and take-profit:** entries (`buy`/`sell`/`long`/`short`) that arrive
without `stop_loss`/`take_profit` get them from the Risk page (Stop-loss and take-profit:
risk : reward and default stop %), priced from the latest mark. Send `stop_loss` in the
message to set your own stop; the take-profit then follows the ratio. The webhook Log shows
the prices, e.g. `buy 1 (SL 49875.0, TP 50625.0)`.

Trigger **Once Per Bar Close**, Webhook URL ticked. `long`/`short` mean "hold this position":
already there → nothing; on the other side → close, then enter; repeats never stack.
`exit_long`/`exit_short` close only a position on that side. `{{time}}` is the bar time, so
the same bar's alert delivered twice is one order.

## 4. Check it

- [ ] Fire the alert once (or set a condition that triggers soon). Within a few seconds:
      Settings → TradingView webhooks → *Log* shows it **accepted** and the order status
      (`done`, or `rejected` with Risk's reason). Orders / Positions show it with origin
      `webhook:<name>`; you get the usual fill / position alerts.
- [ ] A message with a size above the max, or a symbol not ticked, shows **refused** with the
      reason, and you get an *important* alert "Webhook ...".
- [ ] Turn the webhook off: the next alert is refused. Turn it on again (asks for a code).
- [ ] Kill switch on: webhook orders are rejected by Risk, like everything else.

TradingView gives up after 3 seconds (and notes that a webhook can occasionally fail to
arrive), so the app answers at once and does the trading in the background: check the Log,
not TradingView, to see what happened.

## Local test without TradingView (optional)

Only to try the message format on your Mac. In `.env`, temporarily set
`WEBHOOK_ALLOWED_IPS=any`, then:

```bash
bash scripts/local.sh control-up
```

```bash
curl -s -X POST http://localhost:8000/inbound/tradingview/<id> -H 'Content-Type: application/json' -d '{"secret":"<secret>","symbol":"BTCUSD","action":"buy","size":1,"id":"local-1"}'
```

Put `WEBHOOK_ALLOWED_IPS` back to TradingView's four addresses (or delete the line) and run
`control-up` again when you're done.

## Trend zones strategy

`docs/tradingview/trend-zones.pine` is a ready strategy with its own alert messages: one alert,
"Order fills only", message `{{strategy.order.alert_message}}`. Details and evidence:
`docs/strategies/trend_zones.md`.

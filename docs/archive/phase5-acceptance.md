# Phase 5 acceptance: web + phone UI

PLAN.md §12, Phase 5: everything in §7 works in a desktop browser and installed on Android and
iPhone. Testnet (demo.delta.exchange) only.

None of these steps restart the market data agent: they use `control-up`, `trading-up` and
`tunnel-up`, which start only their own services. Do **not** run `local.sh up` or `down` while
the Phase 2 run is going. Keys and secrets go only into your `.env`, never into chat.

## What changed

The web app is a React app built into the `api` image and served by the API itself at
`/app/` on the same address (no extra service, no Node in production). The old `/ui` page
still works but is no longer needed.

```
 Chrome / installed app ──▶ (Cloudflare Access ──▶ Tunnel) ──▶ api :8000
                                                     /app/  web app (static files)
                                                     /...   API + WS /stream
```

## 1. Start it (desktop Chrome)

```bash
git pull
```

```bash
bash scripts/local.sh control-up
```

```bash
bash scripts/local.sh trading-up
```

`control-up` rebuilds the image (the first build also builds the web app; a few minutes).
Open **http://localhost:8000/app/ in Chrome** and sign in with your Phase 4 user (code or
passkey).

- [ ] The header shows **DEMO / TESTNET** in amber and a green dot (live stream connected).
- [ ] **Dashboard**: equity, today / 7 days / 30 days PnL, open positions, agent cards
      (market data, risk, execution, reconciliation, alerts all *running*), recent alerts,
      recent risk rejections, and the big **KILL SWITCH**.
- [ ] **Trade**: pick BTCUSD. Mark price updates about once a second. Fill a small limit buy
      2% below mark: *Before you confirm* shows price, notional, leverage, est. margin,
      est. fee, approx. liquidation price and the risk checks (*would pass*).
      *Review buy order* → *Place buy order*: the order appears under **Orders** and on
      demo.delta.exchange.
- [ ] Try each order type once: market, limit, stop market, stop limit, take-profit market
      and limit, and a bracket (take-profit / stop-loss); post-only, reduce-only and time in
      force.
- [ ] An order above the step-up threshold (2000 USD notional by default, e.g. size 50)
      asks to confirm twice, then asks for a code (or passkey). After the code it goes through
      without a second order being created (same request, same Idempotency-Key).
- [ ] An order that breaks a risk limit shows *would be rejected* with the failing check
      before you send it; if sent anyway, the rejection and reason appear in History →
      Requests and on the dashboard.
- [ ] **Leverage**: *Change…* → new value → asks for a code; the new value shows afterwards.
- [ ] **Orders**: modify price and size, cancel one, *Cancel all*.
- [ ] **Positions**: after a market buy, live PnL, entry, mark, liq. price and distance,
      margin, origin. Close 25%, then 100%; *Close all*. Position opened/closed alerts arrive.
- [ ] **History**: orders (with reject reasons), fills (estimated fee, slippage vs mark),
      closed positions (realized PnL, duration), requests. Filters by symbol, dates and
      origin work; *CSV* downloads trades.csv.
- [ ] **Trade → chart**: candles for 1m / 5m / 1h; the newest candle moves live; your fills show as
      B/S markers, open orders and the position entry/liquidation as lines.
- [ ] **Trade → chart → Bayesian + OB**: on 7m, the trend colours, LONG/SHORT and TP marks match
      your TradingView chart for the same bars (once enough history is stored: the chart
      says if not). *Indicator settings* → change a value → the chart updates → *Save* →
      reload: the value is kept.
- [ ] **Strategies**: lifecycle board (empty until Phase 6).
- [ ] **Risk**: lowering a limit saves without a code; raising one asks for a code.
- [ ] **Audit**: every action above is listed with `user:<you>`.
- [ ] **Settings**: passkeys (add, remove: removing asks for a code), devices and sessions
      (revoke another one; this device is marked), alerts (Web Push on/off, *Send test alert*
      with each severity, alert history).
- [ ] **Kill switch** (header or dashboard): asks *Activate the kill switch?* but **never** for a code;
      orders cancelled, positions closed, a red banner shows on every page. Releasing it asks
      for a code.
- [ ] Idle lock: leave the app alone for the idle time (15 min by default). It locks;
      *Unlock with passkey* or *Unlock with code* brings you back where you were.
- [ ] Sign out, then try `http://localhost:8000/app/positions` directly: you get the login
      screen, not data.

## 2. Phones (Android and iPhone) through the tunnel

Use the Cloudflare Tunnel + Access setup from docs/archive/phase4-acceptance.md step 6 (the `.env`
values `API_ORIGIN`, `API_RP_ID`, `API_TRUST_CF_IP_HEADER` and `TUNNEL_TOKEN`). Then:

```bash
bash scripts/local.sh control-up
```

```bash
bash scripts/local.sh tunnel-up
```

Open `https://trade.<your-domain>/app/` on the phone. Cloudflare Access asks for your email
first, then the app's own login. Passkeys are tied to the domain, so add one again there.

**Android (Chrome)**
- [ ] Menu → *Install app* (or *Add to Home screen*). It opens full screen with its own icon.
- [ ] Settings → Alerts → Web Push *Turn on*, allow notifications; *Send test alert*
      (important): a notification arrives showing only the title and severity.
- [ ] Repeat the main checks from section 1 on the phone: dashboard, a small order with
      review and confirm, close a position, kill switch.

**iPhone (Safari, iOS 16.4 or later)**
- [ ] Share → *Add to Home Screen*, then open it **from the Home Screen icon** (iOS allows
      Web Push only there).
- [ ] Settings → Alerts → Web Push *Turn on*, allow; *Send test alert* (important) arrives on
      the lock screen with a summary only.
- [ ] Passkey sign-in with Face ID; the main checks from section 1.

- [ ] Your router still has no port forwards; the only way in from outside is the tunnel.

Note: `http://localhost:8000/app/` stops working for changes while `API_ORIGIN` points at the
domain (the API checks the Origin of every change). Put the localhost values back to use it
again.

## 3. TradingView webhooks (after section 2, needs the tunnel)

Follow docs/tradingview-webhooks.md: the Cloudflare bypass for TradingView's IPs, a webhook
from Settings → TradingView webhooks, one TradingView alert, then its checklist.

## Result

All boxes ticked = Phase 5 PASS. Send me what failed (a screenshot helps), with
`bash scripts/local.sh logs api` if the API showed an error; otherwise just "phase 5 pass".

# Handoff: where the build stands (2026-12-10)

Read this first in a new session, then PLAN.md (the spec) and CHANGELOG.md (what changed).

## Phase status

| Phase | State | Owner action pending |
|---|---|---|
| 1 Foundations | PASS on the owner's Mac | none |
| 2 Market data | 24 h acceptance run in progress on the Mac | send `bash scripts/local.sh report 24` output; PASS = sign-off |
| 3 Risk / Execution / Reconciliation | **PASS on demo** (docs/phase3-acceptance.md) | none |
| 4 Control API + Alerts | built, 211 tests green, CI green; **not yet run on the Mac** | run docs/phase4-acceptance.md |
| 5 Web + phone UI | **next: not started** (see plan below) | owner chose to start it before Phase 4 sign-off |
| 6 Strategies, 7 Production, 8 Later | not started | |

The owner explicitly allowed overlapping phases (PLAN.md §0 says one at a time). Phase 4 bugs
found on the Mac may surface during Phase 5 testing; fix them in place and note them in the
CHANGELOG.

## Owner environment and rules

- Owner tests on a Mac against **demo.delta.exchange** (testnet). Testnet only until Phase 6
  sign-off. Hosting later: AWS EC2 Mumbai (ap-south-1), Ubuntu 24.04, static IP (Delta India
  whitelists Indian IPs only).
- Keys and secrets live only in the owner's local `.env`. Never ask for them in chat.
- While the Phase 2 run is going: **never** tell the owner to run `local.sh up` or `down` (it
  would restart market_data). `trading-up/down`, `control-up/down`, `tunnel-up/down` are safe
  (they use `--no-deps`). Use `trading-down` rather than cutting Wi-Fi.
- Owner uses Chrome for http://localhost:8000 (Safari may drop Secure cookies on plain http).
- Alerts: **Mattermost** incoming webhook (not Telegram) and **ntfy** (not Pushover), both
  owner choices; plus Web Push (VAPID) and Healthchecks.io.

## Dev loop in a cloud session

Integration tests need Postgres 16 and Redis. In the cloud container they were run with a local
Postgres on port 55432 and Redis on 56379:

```bash
DELTA_TEST_PG_DSN=postgresql://delta@127.0.0.1:55432/postgres \
DELTA_TEST_REDIS_URL=redis://127.0.0.1:56379/15 uv run pytest -q
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

(If those servers are not there, start any Postgres 16 + Redis and point the two variables at
them. Timescale is optional for tests.) CI runs gitleaks, ruff, mypy, shellcheck, pytest,
pip-audit on every push to `main`.

## Phase 5 plan (agreed direction, nothing written yet)

PLAN.md §7 lists the screens: dashboard, trade ticket, positions, open orders, history + CSV,
charts, strategies board (placeholder until Phase 6), risk, audit log, settings, PWA + push.

### Recommended stack change (record in PLAN.md when implemented)

PLAN.md says Next.js. Recommended instead: **Vite + React + TypeScript SPA**, built to static
files and served by the FastAPI app on the same origin. Reasons:
- Next.js static export and App Router emit inline scripts, which break the strict CSP
  (`script-src 'self'`, PLAN.md §8) unless nonces/hashes are added; a Vite build has none.
- Same origin keeps the SameSite=Strict cookies and the Origin/Idempotency-Key CSRF checks
  working with no CORS.
- No Node runtime in production: one container (`api`) serves API + UI. Use a multi-stage
  Docker build (node stage builds `web/`, copied into the Python image).
Charts: TradingView Lightweight Charts (keep its attribution). Node 22 is available.

### API additions the screens need (not built yet)

- `GET /market/products`: tradable products with tick_size, contract_value, notional_type,
  initial_margin / maintenance_margin (**percent** strings, e.g. "0.5" = 0.5%),
  maker/taker_commission_rate (**fractions**, e.g. "0.0005" = 0.05%), default_leverage,
  position_size_limit (all from the products table `raw` JSON; field names verified in the
  Delta docs).
- `GET /market/quote/{symbol}`: latest mark (mark_prices), last trade (ticks), best bid/ask
  (latest orderbook_snapshots), funding (funding_rates), 24 h change, current leverage
  (latest `done` set_leverage intent for the symbol; unknown otherwise).
- `GET /candles?symbol&resolution&limit&mark=`: from the candles table (only MD_SYMBOLS and
  MD_CANDLE_RESOLUTIONS are stored, default BTCUSD,ETHUSD and 1m,5m,1h).
- `POST /orders/preview`: notional, margin estimate (notional / leverage), fee estimate
  (taker, or maker for post-only), **approximate** liquidation price (Delta has no pre-trade
  estimator; isolated vanilla long ≈ entry·(1 − 1/lev + mm%), short ≈ entry·(1 + 1/lev − mm%);
  label it "approx."), whether step-up is needed, and a Risk dry-run (`evaluate()` with
  `load_risk_context`) showing which checks would fail. Changes nothing.
- Settings: list/revoke devices and sessions, delete a passkey (step-up), `GET /alerts`
  (alert_log).
- WS /stream: add `md.mark_price` and `md.candles` for live prices and chart updates.

### Other notes

- Web Push service worker currently lives at `/ui/sw.js` (scope `/ui`); the SPA should take
  over push (move the worker to the app's scope) and keep lock-screen text to summaries
  (PLAN.md §7).
- Tokens never in localStorage: the cookies are httpOnly already; keep it that way.
- Two-step confirm above the step-up threshold; the API already returns
  `403 {"error":"step_up_required"}`: the client should show a code/passkey prompt, call
  `/auth/step-up` (or the passkey variant) and retry with the **same** Idempotency-Key.
- Tests: vitest for client logic, Playwright e2e against a real API (Chromium is
  pre-installed in cloud sessions), plus pytest for the new endpoints. Add a node job to CI.
- Deliver `docs/phase5-acceptance.md` for the owner (desktop browser, then installed on
  Android and iPhone via the Cloudflare Tunnel).

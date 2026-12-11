# Handoff: where the build stands (2026-12-12)

Read this first in a new session, then docs/ROADMAP.md (what is left, in order), PLAN.md
(the spec) and CHANGELOG.md (what changed).

## Phase status

| Phase | State | Owner action pending |
|---|---|---|
| 1 Foundations | PASS on the owner's Mac | none |
| 2 Market data | 24 h acceptance run in progress on the Mac | send `bash scripts/local.sh report 24` output; PASS = sign-off |
| 3 Risk / Execution / Reconciliation | **PASS on demo** (docs/phase3-acceptance.md) | none |
| 4 Control API + Alerts | built, tests green, CI green; **not yet run on the Mac** | run docs/phase4-acceptance.md |
| 5 Web + phone UI | **built**: pytest, vitest and Playwright e2e green; not yet run on the Mac or phones | run docs/phase5-acceptance.md (after Phase 4) |
| 6 Strategies | strategy runner, backtests in the app, two strategies (`mtf_trend`, `ob_bands`) built and tested; **paper trading on testnet not started** | backfill history, then Start one strategy (docs/ROADMAP.md A4–A6) |
| 7 Production, 8 Later | not started | see docs/ROADMAP.md |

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

For the web app: `cd web && npm ci`, then `npm run lint && npm run typecheck && npm test &&
npm run build`, and `npm run e2e` (Playwright; needs the two `DELTA_TEST_*` variables and
`uv sync`; it starts `api/tests/e2e_server.py`: the real API with the real Risk, Execution
and Reconciliation agents against a fake exchange and a fake price feed). Chromium is
pre-installed in cloud sessions; there is no WebKit, so the iPhone project is an iPhone
viewport on Chromium. The e2e server can also be started by hand
(`uv run python -m api.tests.e2e_server`, port 8765, user `e2e`, code from
`GET /__e2e__/totp`) to look at the UI with screenshots.

## Phase 5 (built; see PLAN.md §7 implementation notes and CHANGELOG 0.5.0)

- `web/`: Vite + React + TypeScript SPA served by the API at `/app/` (same origin; Docker
  Node build stage, no Node in production). `api/routes/web.py` serves it; `/` redirects there.
- Main client pieces: `web/src/api.ts` (fetch wrapper: Idempotency-Key, refresh on 401,
  step-up dialog on 403 then retry with the same key), `stream.ts` (WS /stream; events only
  trigger refetches), `lock.ts` (idle lock), `push.ts` + `public/sw.js` (Web Push only).
- New API: `api/routes/market.py` (app-config, products, quote, candles),
  `POST /orders/preview` in `api/routes/trading.py`, devices/sessions/passkey management in
  `api/routes/auth.py`, `GET /alerts` in `api/routes/data.py`, marks and candles on the stream.
- TradingView webhooks (owner request): `api/routes/webhooks.py` (receiver at
  `/inbound/tradingview/{id}` + management), `web/src/pages/Webhooks.tsx`, migration 0004,
  owner guide `docs/tradingview-webhooks.md`. Needs the tunnel and a Cloudflare Access bypass
  for TradingView's IPs on that path only.
- Chart indicator (owner request): `web/src/indicator/` ports the owner's Pine indicator
  "VJ_Bayesian + OB TP" (view only); settings saved as strategy `vj_bayes_ob`. Next step
  for it is Phase 6: run the same logic server-side as a strategy (signals → intents), with a
  backtest, and compare its marks with TradingView's on the same candles first.
- Known gaps: fill fees are estimates (no commission on `v2/user_trades`); funding per closed
  position not tracked; liquidation price is an isolated-margin approximation; chart
  drag-to-modify is Phase 8. The old `/ui` page is still there; remove it once Phase 5 passes.

## Strategy research (started early, owner request)

`docs/strategies/mtf_trend.md`: research tools and results. Stage 2 (live runner) not built.

## Next: Phase 6 (strategies and backtesting)

PLAN.md §4.2, §4.3, §10 and §12 Phase 6: strategy interface, strategy runner, allocator, one
sample strategy, event-driven backtest simulator, backtest runner and report in the UI (the
Strategies page and `POST /backtests` (501 today) are the hooks), lifecycle board. Wait for the
owner's Phase 4/5 results first; fix what they find.

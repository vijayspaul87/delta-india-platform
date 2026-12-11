# Delta Exchange India: multi-agent trading platform

Spec and phase plan: [PLAN.md](PLAN.md). Progress: [CHANGELOG.md](CHANGELOG.md).

**Status:** Phase 3 (risk, execution, reconciliation) accepted on demo.delta.exchange;
Phase 4 (control API, alerts) and Phase 5 (web + phone UI) built and tested, acceptance on
demo pending; Phase 2 24 h report pending. Testnet only. Acceptance steps:
[Phase 2](docs/phase2-acceptance.md), [Phase 3](docs/phase3-acceptance.md),
[Phase 4](docs/phase4-acceptance.md), [Phase 5](docs/phase5-acceptance.md).
What is left, in order: [docs/ROADMAP.md](docs/ROADMAP.md). Status: [docs/HANDOFF.md](docs/HANDOFF.md).

## Quick start (your Mac, Delta demo exchange)

Everything runs locally against Delta's **demo** exchange (demo.delta.exchange, which the API
docs call "testnet"). Nothing needs a server until Phase 7.

```bash
bash scripts/setup_local_mac.sh     # installs Homebrew, git, uv, Docker Desktop; creates .env
# paste your demo READ key into .env (DELTA_READ_API_KEY / DELTA_READ_API_SECRET)
bash scripts/local.sh smoke         # Phase 1 check against demo
bash scripts/local.sh up            # postgres + redis + market data agent
bash scripts/local.sh status        # containers and agent health
bash scripts/local.sh test          # all checks incl. integration tests on the local DB
```

Create demo API keys at demo.delta.exchange → API Keys: **read** permission for
`DELTA_READ_*`, whitelisted to your public IP; a separate key with **trade** permission for
`DELTA_TRADE_*` (Phase 3). Never enable withdrawals on any key.

## Market Data agent

```bash
docker compose -f infra/docker-compose.yml --env-file .env up -d --build   # postgres, redis, agent
uv run python -m engine.scripts.backfill_candles --symbols BTCUSD,ETHUSD --resolutions 1m,1h --days 30
uv run python -m engine.scripts.md_gap_report --hours 24
```

Configure symbols and candle resolutions with `MD_*` variables in `.env` (see `.env.example`).

## Trading (Phase 3)

```bash
bash scripts/local.sh trading-up                              # risk, execution, reconciliation
bash scripts/local.sh trade place BTCUSD buy 1 --limit 49000  # -> Risk -> Execution -> Delta
bash scripts/local.sh trade status                            # orders, positions, agents
bash scripts/local.sh kill                                    # cancel all + flatten
```

Every order, manual or bot, is an *intent*: the Risk agent approves or rejects it with a
reason, and only the Execution agent (the only holder of the trade key) talks to Delta's
order endpoints. `--key K` makes a submit idempotent. Delta's heartbeat dead-man cancels
resting orders if Execution stops acknowledging. Full runbook: `docs/phase3-acceptance.md`.

## Control API and alerts (Phase 4)

```bash
bash scripts/local.sh control-up          # api + web app on http://localhost:8000/app/ + alert agent
bash scripts/local.sh add-user vijay      # prints a TOTP setup key once
bash scripts/local.sh tunnel-up           # optional: Cloudflare Tunnel (TUNNEL_TOKEN in .env)
```

Login with TOTP or a passkey; sensitive actions need a fresh code (step-up), the kill switch
never does. Alerts: info → Mattermost, important → + Web Push + ntfy, critical → ntfy urgent.
Healthchecks.io notices if the whole machine dies. Full runbook:
`docs/phase4-acceptance.md`.

## Web + phone app (Phase 5)

React PWA in `web/`, built into the `api` image and served at `/app/` (same origin, strict
CSP, no Node in production). Open http://localhost:8000/app/ in Chrome after `control-up`;
on phones, open it through the tunnel and install it (Android: *Install app*; iPhone:
*Share → Add to Home Screen*, needed for Web Push). Runbook: `docs/phase5-acceptance.md`.

TradingView alerts can trade through webhooks (Settings → TradingView webhooks; every order
still goes Risk → Execution): `docs/tradingview-webhooks.md`.

```bash
cd web && npm ci
npm run dev                  # http://localhost:5173/app/, proxies the API at API_URL (default :8000)
npm run lint && npm run typecheck && npm test && npm run build
npm run e2e                  # Playwright vs a real API + agents and a fake exchange (needs DELTA_TEST_*)
```

## Safety rails in code

- Testnet is the default; production requires two explicit flags.
- Withdrawal endpoints are refused by the client regardless of key.
- State-changing requests require the trade key, which only the `execution` role can load.
- Secrets are masked in all log output.
- Docker compose blanks each service's keys except the ones it needs (trade key: execution only).
- Never resend on an uncertain order outcome: look up by client order id instead.
- Kill switch: cancels and flattens; never needs step-up; the audit log is append-only (DB trigger).
- The API holds no Delta keys; users are created only from the server shell; every change
  needs a session, a matching Origin and an Idempotency-Key, and is audited.

## Dev checks

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
# integration tests also need a Postgres and Redis:
DELTA_TEST_PG_DSN=postgresql://delta:pw@localhost:5432/postgres DELTA_TEST_REDIS_URL=redis://:pw@localhost:6379/15 uv run pytest
pre-commit install            # gitleaks + ruff on every commit
```

# Changelog

## [Unreleased]

_Nothing yet._

## [0.2.0] Phase 2: Market data, 2026-12-10

### Added
- `engine.common.delta.ws`: WebSocket client for the public and private feeds. It enables the
  server heartbeat and reconnects if nothing arrives for 35 s, signs `key-auth`, re-subscribes
  after every reconnect, backs off with jitter, caps reconnects below Delta's 150 per 5 min per
  IP limit, waits 7 min after an HTTP 429 handshake, and runs an `on_connected` hook (REST
  resync) before reading further messages.
- `engine.common.marketdata`: typed events and parsers for ticker, ob_l1, trades, mark_price,
  candlesticks, funding_rate, product_updates, system_status, orders, positions, margins and
  v2/user_trades. A local order book from `ob_updates` checks the sequence and Delta's CRC32
  checksum on every message. A candle tracker, a Postgres store (batched, idempotent),
  candle backfill and REST verification, and data-quality report helpers.
- `engine.common.bus`: Redis Streams publisher (capped streams) and agent health keys.
- `engine/db/migrations/0001_market_data.sql` + migrator: products, candles, ticks,
  orderbook_snapshots, mark_prices, funding_rates, data_gaps, system_events. With
  TimescaleDB it also sets up hypertables, compression and retention; plain Postgres works too.
- Market Data agent (`python -m engine.agents.market_data`): stores and publishes all feeds,
  records outages and book desyncs in `data_gaps`, backfills candles after an outage, verifies
  recent candles against REST every minute, takes a REST snapshot of open orders, positions and
  wallet after each private reconnect, and publishes health every 5 s.
- `scripts/backfill_candles.py` (idempotent, resumable) and `scripts/md_gap_report.py`
  (Phase 2 acceptance report).
- Engine Dockerfile and a `market_data` service in docker compose (non-root, read-only FS).
- CI runs the integration tests against TimescaleDB and Redis service containers.

### Changed
- Rate limits are now verified against the docs: quota 20000 per fixed 5-min window, weights
  3/5/10/25, `X-RATE-LIMIT-RESET` (ms) honoured on 429. Our limiter keeps 10% headroom.
- Product list follows cursor pagination.

### Findings from the docs and the live testnet feed
- Candle messages carry `cst` (candle start, µs). The docs sample omits it.
- The server heartbeat arrived about every 5 s on testnet (docs say 30 s); the 35 s watchdog
  covers both.
- The signature printed in the docs' signing example does not match its own openssl command;
  our signer matches the official client and the live API.
- The last live update of a candle sometimes misses the final trade, so the WS candle can
  differ from REST. REST is treated as authoritative and stored over the WS version.
- Order book resync uses a fresh `ob_updates` snapshot (full depth, sequence and checksum
  checked) instead of the REST L2 endpoint.

### Verification
- 93 unit and integration tests (local Postgres 16 and Redis). Timescale-specific SQL is only
  exercised in CI and by `docker compose`.
- Live run against the testnet public feed (4 min, BTCUSD + ETHUSD): connection cut forcibly at
  90 s, reconnected in 1.7 s, outage recorded and backfilled; every candle that closed while the
  agent ran was stored and matched REST.
- Not yet run: the private feed (needs your key and an Indian IP), and the 24 h acceptance run.
  See `docs/phase2-acceptance.md`.

## [0.1.1] Hosting region

### Changed
- Hosting region moved from AWS ap-northeast-1 (Tokyo) to **ap-south-1 (Mumbai)**:
  Delta India API key IP whitelists only accept Indian IP addresses, so a Tokyo Elastic IP
  cannot be whitelisted. Trade-off: about 70–120 ms added per round trip to the exchange
  (estimate, to be measured). PLAN.md §1, §8, §9, §12 updated; default `AWS_REGION` is now
  `ap-south-1`.

## [0.1.0] Phase 1: Foundations (testnet), 2026-12-10

### Added
- Monorepo layout per PLAN.md §3 (`engine/`, `api/`, `web/`, `infra/`, `docs/`).
- `engine.common.config`: settings; testnet is the default; production needs
  `DELTA_ENV=production` **and** `DELTA_ALLOW_PRODUCTION=true`.
- `engine.common.secrets`: env (local) and AWS Secrets Manager backends; separate read/trade
  keys; only `AGENT_ROLE=execution` can load the trade key.
- `engine.common.logging`: JSON/console logging with masking of registered secret values,
  api-key/signature/password/token fields and bearer tokens.
- `engine.common.delta`: async REST client (httpx) with request signing, weighted rate
  limiting, GET-only retries with backoff, envelope parsing, and hard guards:
  withdrawal paths always refused; any non-GET call requires the trade key.
- `engine.common.ratelimit`: weighted sliding-window limiter with 429 back-off.
- `engine.common.products`: product cache (id↔symbol, tick size, contract value, price rounding).
- `engine/scripts/phase1_smoke.py` and opt-in `-m testnet` integration tests.
- `infra/docker-compose.yml`: Postgres 16 + TimescaleDB, Redis (password, localhost-only ports).
- gitleaks config + pre-commit, GitHub Actions CI (ruff, mypy strict, pytest, pip-audit, gitleaks).

### Verification notes / open items
- docs.delta.exchange was **not reachable** from the build environment. API details were
  confirmed instead from the official `delta-rest-client` v1.0.14 source:
  base URLs, signing (`METHOD + ts_seconds + path + "?query" + compact_json_body`,
  HMAC-SHA256 hex), headers (`api-key`, `timestamp`, `signature`), response envelope
  (`success`/`result`/`error`) and the read endpoint paths. Tests assert our signer is
  byte-identical to the official one.
- **Still UNVERIFIED, must confirm in docs before Phase 3:** rate-limit quota, window and
  per-endpoint weights (`DELTA_RATE_LIMITS.verified = False`, conservative placeholders);
  the 429 reset header; the signature validity window; products pagination.
- Rate limiter is in-process. Phase 3 needs a Redis-backed shared limiter (same interface).
- Phase 1 acceptance **PASSED** on Delta India testnet (2026-12-10, run locally with a
  read-only key whitelisted to an Indian IP): 703 products, 703 tickers, 4 wallet balances
  (USD, INR, BTC, ETH). The signed wallet call confirms request signing works against the
  live API.

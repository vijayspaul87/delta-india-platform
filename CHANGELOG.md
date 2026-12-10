# Changelog

## [Unreleased]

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

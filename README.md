# Delta Exchange India: multi-agent trading platform

Spec and phase plan: [PLAN.md](PLAN.md). Progress: [CHANGELOG.md](CHANGELOG.md).

**Status:** Phase 2 (market data), testnet only. Acceptance steps: [docs/phase2-acceptance.md](docs/phase2-acceptance.md).

## Quick start (local, testnet)

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), Docker.

```bash
cp .env.example .env          # then fill in TESTNET read key (testnet.delta.exchange → API keys)
uv sync
uv run pytest                 # unit tests (no network)
docker compose -f infra/docker-compose.yml --env-file .env up -d
uv run python -m engine.scripts.phase1_smoke   # Phase 1 acceptance check against testnet
DELTA_RUN_TESTNET=1 uv run pytest -m testnet  # same, as tests
```

Create testnet API keys with **read** permission for `DELTA_READ_*`. Do not create the trade key
until Phase 3. Never enable withdrawal permission on any key.

## Market Data agent

```bash
docker compose -f infra/docker-compose.yml --env-file .env up -d --build   # postgres, redis, agent
uv run python -m engine.scripts.backfill_candles --symbols BTCUSD,ETHUSD --resolutions 1m,1h --days 30
uv run python -m engine.scripts.md_gap_report --hours 24
```

Configure symbols and candle resolutions with `MD_*` variables in `.env` (see `.env.example`).

## Safety rails in code

- Testnet is the default; production requires two explicit flags.
- Withdrawal endpoints are refused by the client regardless of key.
- State-changing requests require the trade key, which only the `execution` role can load.
- Secrets are masked in all log output.

## Dev checks

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
# integration tests also need a Postgres and Redis:
DELTA_TEST_PG_DSN=postgresql://delta:pw@localhost:5432/postgres DELTA_TEST_REDIS_URL=redis://:pw@localhost:6379/15 uv run pytest
pre-commit install            # gitleaks + ruff on every commit
```

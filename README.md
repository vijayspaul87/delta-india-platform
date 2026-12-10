# Delta Exchange India: multi-agent trading platform

Spec and phase plan: [PLAN.md](PLAN.md). Progress: [CHANGELOG.md](CHANGELOG.md).

**Status:** Phase 2 (market data), testnet only. Acceptance steps: [docs/phase2-acceptance.md](docs/phase2-acceptance.md).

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
`DELTA_READ_*`, whitelisted to your public IP. No trade key until Phase 3. Never enable
withdrawals on any key.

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

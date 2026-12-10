# Delta Exchange India: multi-agent trading platform

Spec and phase plan: [PLAN.md](PLAN.md). Progress: [CHANGELOG.md](CHANGELOG.md).

**Status:** Phase 1 (foundations, testnet only).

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

## Safety rails in code

- Testnet is the default; production requires two explicit flags.
- Withdrawal endpoints are refused by the client regardless of key.
- State-changing requests require the trade key, which only the `execution` role can load.
- Secrets are masked in all log output.

## Dev checks

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
pre-commit install            # gitleaks + ruff on every commit
```

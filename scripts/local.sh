#!/usr/bin/env bash
# Run the platform locally against the Delta demo exchange (testnet).
#
#   bash scripts/local.sh up        build and start postgres, redis and the market data agent
#   bash scripts/local.sh status    containers + agent health
#   bash scripts/local.sh logs      follow agent logs (Ctrl-C to stop following)
#   bash scripts/local.sh report    data-quality report (Phase 2 acceptance), default 24h
#   bash scripts/local.sh smoke     Phase 1 check: products, tickers, wallet on demo
#   bash scripts/local.sh test      lint, type checks, unit + integration tests (uses the stack's DB)
#   bash scripts/local.sh down      stop everything (data is kept)
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -f .env ]] || { echo "No .env. Run: bash scripts/setup_local_mac.sh"; exit 1; }
COMPOSE=(docker compose -f infra/docker-compose.yml --env-file .env)
envval() { grep -E "^$1=" .env | head -1 | cut -d= -f2-; }

case "${1:-}" in
  up)
    grep -qE '^DELTA_ENV=production' .env && { echo "Refusing: .env points at production."; exit 1; }
    "${COMPOSE[@]}" up -d --build
    echo "Started. Give it a minute, then: bash scripts/local.sh status"
    ;;
  status)
    "${COMPOSE[@]}" ps
    echo
    # shellcheck disable=SC2016  # $REDIS_PASSWORD expands inside the container
    "${COMPOSE[@]}" exec -T redis sh -c \
      'redis-cli -a "$REDIS_PASSWORD" --no-auth-warning get health:market_data' \
      | python3 -m json.tool 2>/dev/null || echo "(no health yet: agent starting or down)"
    ;;
  logs)
    "${COMPOSE[@]}" logs -f --tail 100 market_data
    ;;
  report)
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.md_gap_report --hours "${2:-24}"
    ;;
  smoke)
    uv run python -m engine.scripts.phase1_smoke
    ;;
  test)
    pw_pg="$(envval POSTGRES_PASSWORD)"; pw_redis="$(envval REDIS_PASSWORD)"
    uv run ruff check . && uv run ruff format --check . && uv run mypy
    DELTA_TEST_PG_DSN="postgresql://delta:${pw_pg}@localhost:5432/postgres" \
    DELTA_TEST_REDIS_URL="redis://:${pw_redis}@localhost:6379/15" \
    DELTA_TEST_REQUIRE_TIMESCALE=1 \
      uv run pytest -q
    ;;
  down)
    "${COMPOSE[@]}" down
    ;;
  *)
    sed -n '2,11p' "$0"; exit 1
    ;;
esac

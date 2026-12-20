#!/usr/bin/env bash
# Run the platform locally against the Delta demo exchange (testnet).
#
#   bash scripts/local.sh up        build and start postgres, redis and the market data agent
#   bash scripts/local.sh status    containers + agent health
#   bash scripts/local.sh logs      follow agent logs (Ctrl-C to stop following)
#   bash scripts/local.sh report    data-quality report (Phase 2 acceptance), default 24h
#   bash scripts/local.sh smoke     Phase 1 check: products, tickers, wallet on demo
#   bash scripts/local.sh test      lint, type checks, unit + integration tests (uses the stack's DB)
#   bash scripts/local.sh web-test  web app: lint, type checks, unit tests, build (needs Node)
#   bash scripts/local.sh e2e       browser tests: desktop, Android and iPhone screens (after web-test)
#   bash scripts/local.sh down      stop everything (data is kept)
#
# Phase 3 (trading on demo; needs DELTA_TRADE_API_KEY in .env):
#   bash scripts/local.sh trading-up     start risk, execution, reconciliation, strategy runner
#                                        (does not restart the market data agent)
#   bash scripts/local.sh trade ARGS     trading CLI, e.g.: trade place BTCUSD buy 1 --limit 49000
#   bash scripts/local.sh kill           KILL SWITCH: cancel all orders, close all positions
#   bash scripts/local.sh trading-down   stop the trading agents (dead-man cancels orders)
#   bash scripts/local.sh keycheck       key/secret lengths and stray characters (never the values),
#                                        as .env has them and as the execution container sees them
#
# Phase 4 (control API and web app on http://localhost:8000/app/, and the Alert agent):
#   bash scripts/local.sh add-user NAME  create a login; prints the TOTP secret ONCE
#   bash scripts/local.sh admin ARGS     user admin, e.g.: admin list-users | admin vapid
#   bash scripts/local.sh control-up     start the API, Alerts, Jarvis, Autopilot, setups, reviewer, news
#   bash scripts/local.sh control-down   stop them
#   bash scripts/local.sh tunnel-up      start the Cloudflare Tunnel (needs TUNNEL_TOKEN)
#   bash scripts/local.sh tunnel-down    stop the tunnel
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -f .env ]] || { echo "No .env. Run: bash scripts/bootstrap.sh"; exit 1; }
# Exit code 1 from the trade CLI means "rejected", not a Docker problem: hide Docker
# Desktop's "What's next" hint that it prints after any non-zero exit.
export DOCKER_CLI_HINTS=false
COMPOSE=(docker compose -f infra/docker-compose.yml --env-file .env)
TRADING=(risk execution reconciliation strategy_runner)
CONTROL=(api alerts setups autopilot reviewer jarvis news)
ALL_PROFILES=(--profile trading --profile control --profile tunnel)
no_prod() { grep -qE '^DELTA_ENV=production' .env && { echo "Refusing: .env points at production."; exit 1; } || true; }
envval() { grep -E "^$1=" .env | head -1 | cut -d= -f2-; }

case "${1:-}" in
  up)
    no_prod
    "${COMPOSE[@]}" up -d --build
    echo "Started. Give it a minute, then: bash scripts/local.sh status"
    ;;
  status)
    "${COMPOSE[@]}" "${ALL_PROFILES[@]}" ps
    echo
    for agent in market_data "${TRADING[@]}" "${CONTROL[@]:1}"; do
      echo "== ${agent}"
      # \$REDIS_PASSWORD is expanded inside the redis container, not here
      "${COMPOSE[@]}" exec -T redis sh -c \
        "redis-cli -a \"\$REDIS_PASSWORD\" --no-auth-warning get health:${agent}" \
        | python3 -m json.tool 2>/dev/null || echo "(no health: not running)"
    done
    ;;
  logs)
    "${COMPOSE[@]}" "${ALL_PROFILES[@]}" logs -f --tail 100 "${2:-market_data}"
    ;;
  trading-up)
    no_prod
    grep -qE '^DELTA_TRADE_API_KEY=.+' .env || { echo "DELTA_TRADE_API_KEY missing in .env"; exit 1; }
    "${COMPOSE[@]}" --profile trading build "${TRADING[@]}"
    "${COMPOSE[@]}" --profile trading up -d --no-deps "${TRADING[@]}"
    echo "Trading agents started. Check: bash scripts/local.sh status"
    ;;
  trading-down)
    "${COMPOSE[@]}" --profile trading stop "${TRADING[@]}"
    echo "Stopped. Delta's dead-man switch cancels open orders within ~30 s."
    ;;
  control-up)
    no_prod
    "${COMPOSE[@]}" --profile control build "${CONTROL[@]}"
    "${COMPOSE[@]}" --profile control up -d --no-deps "${CONTROL[@]}"
    echo "Web app: http://localhost:8000/app/   (create a login first: bash scripts/local.sh add-user NAME)"
    echo "(Everything at once, from scratch: bash scripts/bootstrap.sh)"
    ;;
  control-down)
    "${COMPOSE[@]}" --profile control stop "${CONTROL[@]}"
    ;;
  add-user)
    [[ -n "${2:-}" ]] || { echo "usage: add-user NAME"; exit 1; }
    "${COMPOSE[@]}" --profile control run --rm --no-deps api python -m api.admin add-user "$2"
    ;;
  admin)
    shift
    "${COMPOSE[@]}" --profile control run --rm --no-deps api python -m api.admin "$@"
    ;;
  tunnel-up)
    grep -qE '^TUNNEL_TOKEN=.+' .env || { echo "TUNNEL_TOKEN missing in .env"; exit 1; }
    "${COMPOSE[@]}" --profile tunnel up -d --no-deps cloudflared
    ;;
  tunnel-down)
    "${COMPOSE[@]}" --profile tunnel stop cloudflared
    ;;
  trade)
    shift
    "${COMPOSE[@]}" --profile trading run --rm --no-deps risk python -m engine.scripts.trade "$@"
    ;;
  kill)
    "${COMPOSE[@]}" --profile trading run --rm --no-deps risk \
      python -m engine.scripts.trade kill --reason "${2:-manual kill (local.sh)}"
    ;;
  report)
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.md_gap_report --hours "${2:-24}"
    ;;
  keycheck)
    echo "== as read from .env on this Mac"
    uv run python -m engine.scripts.keycheck || true
    echo
    echo "== as the execution container receives them (read key is blank there by design)"
    "${COMPOSE[@]}" --profile trading run --rm --no-deps -T execution \
      python -m engine.scripts.keycheck || true
    ;;
  smoke)
    uv run python -m engine.scripts.phase1_smoke
    ;;
  web-test)
    (cd web && { [[ -d node_modules ]] || npm ci; } && npm run lint && npm run typecheck \
      && npm test && npm run build)
    ;;
  e2e)
    pw_pg="$(envval POSTGRES_PASSWORD)"; pw_redis="$(envval REDIS_PASSWORD)"
    (cd web && npx playwright install chromium && \
      DELTA_TEST_PG_DSN="postgresql://delta:${pw_pg}@localhost:5432/postgres" \
      DELTA_TEST_REDIS_URL="redis://:${pw_redis}@localhost:6379/14" \
      npm run e2e)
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
    awk 'NR > 1 && /^#/ {print} /^set /{exit}' "$0"; exit 1
    ;;
esac

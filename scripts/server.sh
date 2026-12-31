#!/usr/bin/env bash
# Run TradeArena on the live server (Ubuntu 24.04 VPS, set up by infra/vps/provision.sh).
# See docs/SERVER_RUNBOOK.md. Everything runs in Docker; the only way in from outside is the
# Cloudflare Tunnel (no open ports).
#
#   bash scripts/server.sh up            start everything (data, trading, API + alerts, tunnel)
#   bash scripts/server.sh status        containers + agent health + which exchange (TESTNET/LIVE)
#   bash scripts/server.sh logs [svc]    follow a service's logs (default market_data)
#   bash scripts/server.sh report [h]    market data check (default 24 h)
#   bash scripts/server.sh backfill SYMS [d]  all candles 1m..1d for symbols, e.g. BTCUSD 365
#   bash scripts/server.sh history [d]      Delta 1m BTCUSD + XAUTUSD for backtests (730 d; gold since 2026-04)
#   bash scripts/server.sh backfill-flow [d]  BTC 1m/5m candles + funding/OI history (365 d)
#   bash scripts/server.sh frvp-backtest [d]  FRVP POC retest backtest, BTC + ETH (read-only)
#   bash scripts/server.sh strategy-tuneup    weekly tune-up now: re-test strategies, judge alerts
#   bash scripts/server.sh learn              fill the learning screens now (exit scoreboard, missed
#                                        ideas) and print a report to paste to Claude; places nothing
#   bash scripts/server.sh tardis-check [day] [SYMBOLS]  Tardis data vs Delta's candles (read-only)
#   bash scripts/server.sh bybit-load [SYMS] [from]  years of Bybit 1m history, for backtests
#   bash scripts/server.sh bybit-check [SYMS] [d]    Bybit history vs Delta's real candles
#   bash scripts/server.sh bybit-forget [SYMS]       delete the Bybit history
#   bash scripts/server.sh jarvis-bench       Jarvis: right tool for 30 owner requests (cents)
#   bash scripts/server.sh jarvis-ideas       Jarvis: its build list, to paste into Claude Code
#   bash scripts/server.sh jarvis-spend [n]   today's whole AI bill (Jarvis + check-ins, reviews), last n paid thoughts
#   bash scripts/server.sh strategies    each strategy's state, last runner event, open trades
#   bash scripts/server.sh errors [n]    last n refused / failed order actions and why, open SL / TP
#   bash scripts/server.sh kill          KILL SWITCH: cancel all orders, close all positions
#   bash scripts/server.sh update        git pull, rebuild, restart (asks first; the app's
#                                        Settings -> Deployments does the same, see the runbook),
#                                        then waits until every part is healthy or names the ones not
#   bash scripts/server.sh check         only that last check
#   bash scripts/server.sh deployer      what the Deploy button's deployer last did
#   bash scripts/server.sh backup        run the nightly backup now
#   bash scripts/server.sh down          stop the trading agents and the API (data keeps running)
#   bash scripts/server.sh add-user NAME create a login (prints the TOTP secret once)
#   bash scripts/server.sh claude-token  the app's AI on your Claude plan: sign in (works from a
#                                        phone over SSH), token saved to .env, AI services restarted
#   New server after a loss: infra/vps/recover.sh (runbook §11).
#
# Live trading needs, in .env: DELTA_ENV=production and DELTA_ALLOW_PRODUCTION=true. When they
# are set, `up` and `update` ask you to type LIVE before starting.
set -euo pipefail
cd "$(dirname "$0")/.."

[[ -f .env ]] || { echo "No .env (see docs/SERVER_RUNBOOK.md, step 4)."; exit 1; }
[[ -r .env ]] || { echo "Cannot read .env as $(whoami): it must belong to this user (as root: chown tradearena:tradearena .env)."; exit 1; }
[[ "$(stat -c %U .env)" == "$(whoami)" ]] || { echo "Refusing: .env belongs to $(stat -c %U .env), not $(whoami). Run app commands as the tradearena user (sudo -iu tradearena)."; exit 1; }
perm=$(stat -c %a .env)
[[ "$perm" == "600" ]] || { echo "Refusing: .env must be readable by its owner only (chmod 600 .env), it is $perm."; exit 1; }
export DOCKER_CLI_HINTS=false
COMPOSE=(docker compose -f infra/docker-compose.yml --env-file .env)
envval() { grep -E "^$1=" .env | head -1 | cut -d= -f2- | tr -d '"'"'"; }
ALL=(--profile trading --profile control)
# The Cloudflare tunnel only once .env has TUNNEL_TOKEN; Prometheus + Grafana only once it
# has GRAFANA_ADMIN_PASSWORD (runbook step 7). engine/scripts/deployer.py uses the same rule.
[[ -n "$(envval TUNNEL_TOKEN)" ]] && ALL+=(--profile tunnel)
[[ -n "$(envval GRAFANA_ADMIN_PASSWORD)" ]] && ALL+=(--profile monitoring)
# Mattermost only once .env has MATTERMOST_DB_PASSWORD (runbook §9, "Mattermost").
[[ -n "$(envval MATTERMOST_DB_PASSWORD)" ]] && ALL+=(--profile chat)

# Mattermost's own database and user in the shared Postgres (idempotent).
mattermost_db() {
  [[ -n "$(envval MATTERMOST_DB_PASSWORD)" ]] || return 0
  [[ "$(envval MATTERMOST_DB_PASSWORD)" =~ ^[A-Za-z0-9]{24,}$ ]] || {
    echo "MATTERMOST_DB_PASSWORD must be 24+ letters/digits (openssl rand -hex 24)."; exit 1; }
  "${COMPOSE[@]}" up -d --wait postgres
  "${COMPOSE[@]}" exec -T postgres psql -q -U delta -d delta -v ON_ERROR_STOP=1 \
    -v pw="$(envval MATTERMOST_DB_PASSWORD)" >/dev/null <<'SQL'
SELECT format('CREATE ROLE mmuser LOGIN PASSWORD %L', :'pw')
  WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'mmuser') \gexec
SELECT format('ALTER ROLE mmuser PASSWORD %L', :'pw') \gexec
SELECT 'CREATE DATABASE mattermost OWNER mmuser'
  WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'mattermost') \gexec
SQL
}
is_live() { [[ "$(envval DELTA_ENV)" == "production" ]]; }

confirm_live() {
  if is_live; then
    [[ "$(envval DELTA_ALLOW_PRODUCTION)" == "true" ]] || {
      echo "DELTA_ENV=production needs DELTA_ALLOW_PRODUCTION=true in .env."; exit 1; }
    echo "This server trades REAL MONEY on Delta Exchange India."
    read -r -p "Type LIVE to continue: " answer
    [[ "$answer" == "LIVE" ]] || { echo "Not started."; exit 1; }
  else
    echo "Exchange: TESTNET (demo)."
  fi
}

case "${1:-}" in
  up)
    confirm_live
    mattermost_db
    "${COMPOSE[@]}" "${ALL[@]}" up -d --build
    echo "Started. Check: bash scripts/server.sh status"
    ;;
  status)
    if is_live; then echo "Exchange: LIVE (real money)"; else echo "Exchange: TESTNET"; fi
    "${COMPOSE[@]}" "${ALL[@]}" ps
    for agent in market_data risk execution reconciliation strategy_runner alerts news setups reviewer jarvis; do
      echo "== ${agent}"
      "${COMPOSE[@]}" exec -T redis sh -c \
        "redis-cli -a \"\$REDIS_PASSWORD\" --no-auth-warning get health:${agent}" \
        | python3 -m json.tool 2>/dev/null || echo "(no health: not running)"
    done
    ;;
  logs)
    "${COMPOSE[@]}" "${ALL[@]}" logs -f --tail 100 "${2:-market_data}"
    ;;
  report)
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.md_gap_report --hours "${2:-24}"
    ;;
  backfill)
    # a symbol's chart history: all resolutions for charting (1m through 1d)
    # (1m here stays at 40 days for the chart; years of 1m for backtests: `server.sh history`)
    # TRADE candles first (limited window), then MARK candles (full 365-day history)
    [[ -n "${2:-}" ]] || { echo "usage: bash scripts/server.sh backfill SYMBOLS [days], e.g. BTCUSD 365"; exit 1; }
    local_days="${3:-365}"
    # For trade candles: limit to 40 days for 1m/5m on high-volume symbols, otherwise full range
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.backfill_candles \
      --symbols "$2" --resolutions 1m,5m,15m,30m,1h,4h,1d --days 40
    # For mark candles: full range (365 days by default, overrides the 40-day limit above)
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.backfill_candles \
      --symbols "$2" --resolutions 1m,5m,15m,30m,1h,4h,1d --days "$local_days" --mark
    ;;
  history)
    # Delta's own 1m candles for the lab and research: Delta serves ~2 years for BTCUSD (XAUTUSD
    # since 2026-04). Resumable: a second run fetches only what is missing. Public data, no keys.
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.backfill_candles \
      --symbols BTCUSD,XAUTUSD --resolutions 1m --days "${2:-730}"
    ;;
  backfill-flow)
    # real 1m candles (with volume): trade candles for 40 days (API limit), mark candles full range
    # Delta's funding / open-interest history across all resolutions
    local_days="${2:-365}"
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.backfill_candles \
      --symbols BTCUSD --resolutions 1m,5m --days 40
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.backfill_candles \
      --symbols BTCUSD --resolutions 1m,5m --days "$local_days" --mark
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.backfill_candles \
      --symbols FUNDING:BTCUSD,OI:BTCUSD --resolutions 5m --days "$local_days"
    ;;
  strategies)
    # read-only: why a strategy is (not) trading
    "${COMPOSE[@]}" exec -T postgres psql -U delta -d delta -P pager=off \
      -c "SELECT name, state, paused FROM strategies ORDER BY name" \
      -c "SELECT DISTINCT ON (name) name, to_char(ts, 'DD Mon HH24:MI') AS utc, kind,
            left(detail::text, 110) AS detail FROM strategy_events ORDER BY name, id DESC" \
      -c "SELECT strategy, mode, side, size, entry, stop_loss, take_profit,
            to_char(opened_at, 'DD Mon HH24:MI') AS opened_utc FROM bot_trades
            WHERE closed_at IS NULL ORDER BY opened_at"
    ;;
  errors)
    # read-only: recent refused / failed order actions with the reason (Risk's or the
    # exchange's), and the open stop-loss / take-profit orders as Delta reported them
    n="${2:-10}"
    [[ "$n" =~ ^[0-9]+$ ]] || { echo "usage: server.sh errors [count]"; exit 1; }
    "${COMPOSE[@]}" exec -T postgres psql -U delta -d delta -P pager=off \
      -c "SELECT to_char(created_at AT TIME ZONE 'Asia/Kolkata', 'DD Mon HH24:MI') AS ist, action, symbol, status, left(coalesce(reject_reason, error, ''), 200) AS why FROM order_intents WHERE status IN ('failed', 'rejected', 'unknown') ORDER BY created_at DESC LIMIT $n" \
      -c "SELECT id, symbol, stop_order_type, size, unfilled_size, stop_price, bracket_order, state FROM orders WHERE stop_order_type IS NOT NULL AND state IN ('open', 'pending') ORDER BY id DESC"
    ;;
  strategy-tuneup)
    # the weekly tune-up, now: strategies re-tested (changes come as Jarvis cards), alert kinds
    "${COMPOSE[@]}" run --rm market_data python -m engine.analysis.tuneup
    ;;
  learn)
    # replays ideas on saved prices and prints a report: no AI, no orders, no settings
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.learncheck
    ;;
  jarvis-spend)
    # read-only: the whole AI bill today (UTC day): Jarvis's thoughts and every other AI call
    # (market check-ins, trade reviews, the analyst); quick answers ($0) are left out
    n="${2:-25}"
    [[ "$n" =~ ^[0-9]+$ ]] || { echo "usage: server.sh jarvis-spend [count]"; exit 1; }
    day="date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
    "${COMPOSE[@]}" exec -T postgres psql -U delta -d delta -P pager=off \
      -c "SELECT origin, trigger_kind, model, count(*) AS n, round(sum(cost_usd), 3) AS usd FROM jarvis_tasks WHERE created_at >= $day GROUP BY 1, 2, 3 ORDER BY usd DESC" \
      -c "SELECT purpose AS other_ai, model, count(*) AS n, round(sum(cost_usd), 3) AS usd FROM ai_usage WHERE ts >= $day GROUP BY 1, 2 ORDER BY usd DESC" \
      -c "SELECT round(j, 3) AS jarvis_usd, round(o, 3) AS other_usd, round(j + o, 3) AS total_usd_today_utc FROM (SELECT (SELECT coalesce(sum(cost_usd), 0) FROM jarvis_tasks WHERE created_at >= $day) AS j, (SELECT coalesce(sum(cost_usd), 0) FROM ai_usage WHERE ts >= $day) AS o) x" \
      -c "SELECT to_char(created_at AT TIME ZONE 'Asia/Kolkata', 'DD Mon HH24:MI') AS ist, trigger_kind, model, round(cost_usd, 3) AS usd, left(title, 90) AS title FROM jarvis_tasks WHERE cost_usd > 0 ORDER BY created_at DESC LIMIT $n"
    ;;
  jarvis-ideas)
    # Jarvis's build list as Markdown, to paste into a Claude Code session
    "${COMPOSE[@]}" run --rm jarvis python -m engine.jarvis.ideas
    ;;
  jarvis-bench)
    # does Jarvis pick the right tool? one short AI call per request (a few cents)
    "${COMPOSE[@]}" run --rm jarvis python -m engine.jarvis.bench
    ;;
  frvp-backtest)
    # FRVP POC retest ideas backtested on the server's real data (read-only)
    d="${2:-180}"
    [[ "$d" =~ ^[0-9]+$ ]] || { echo "usage: server.sh frvp-backtest [days]"; exit 1; }
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.frvp_backtest --days "$d"
    ;;
  tardis-check)
    # read-only: is Tardis.dev's Delta India data accurate? its trades for one day as 1m
    # candles vs Delta's own 1m candles (default: the 1st of this month, free on Tardis)
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.tardis_check ${2:+"$2"} ${3:+"$3"}
    ;;
  bybit-load)
    # Bybit's public trade archive -> 1m candles as BYBIT:<symbol> (backtests only; resumable:
    # run it again after a break and it loads only what is missing). Default BTCUSD,XAUTUSD.
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.bybit_history load \
      ${2:+"$2"} ${3:+"$3"}
    ;;
  bybit-check)
    # read-only: stored Bybit history vs Delta's production 1m candles (last 30 days)
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.bybit_history check \
      ${2:+"$2"} ${3:+"$3"}
    ;;
  bybit-forget)
    read -r -p "Delete the stored Bybit history (${2:-BTCUSD,XAUTUSD})? Type yes: " ok
    [[ "$ok" == "yes" ]] || { echo "kept"; exit 0; }
    "${COMPOSE[@]}" run --rm market_data python -m engine.scripts.bybit_history forget ${2:+"$2"}
    ;;
  kill)
    "${COMPOSE[@]}" --profile trading run --rm --no-deps risk \
      python -m engine.scripts.trade kill --reason "${2:-manual kill (server.sh)}"
    ;;
  update)
    git fetch origin main
    git log --oneline HEAD..origin/main
    read -r -p "Deploy these commits? (yes/no) " answer
    [[ "$answer" == "yes" ]] || { echo "Not deployed."; exit 1; }
    git merge --ff-only origin/main
    confirm_live
    mattermost_db
    # the deployer's next check adds this update to Settings -> Deployments -> History
    "${COMPOSE[@]}" "${ALL[@]}" up -d --build
    python3 -m engine.scripts.deployer check # says which part did not come back
    ;;
  check)
    python3 -m engine.scripts.deployer check
    ;;
  deployer)
    systemctl list-timers tradearena-deployer.timer --no-pager || true
    journalctl -u tradearena-deployer --no-pager -n 30 2>/dev/null \
      || echo "(journal needs: sudo journalctl -u tradearena-deployer -n 30)"
    ;;
  backup)
    sudo /usr/local/sbin/tradearena-backup
    ;;
  prepare-db)
    # Used by infra/vps/recover.sh: data services only, Mattermost's database ready.
    "${COMPOSE[@]}" up -d --wait postgres redis
    mattermost_db
    ;;
  down)
    "${COMPOSE[@]}" --profile trading --profile control stop risk execution reconciliation \
      strategy_runner api alerts news setups reviewer jarvis
    echo "Orders and stop-losses that rest on Delta stay there, but nothing trails or manages them now."
    echo "To cancel and close everything instead: bash scripts/server.sh kill"
    ;;
  add-user)
    [[ -n "${2:-}" ]] || { echo "usage: server.sh add-user NAME"; exit 1; }
    "${COMPOSE[@]}" --profile control run --rm --no-deps api python -m api.admin add-user "$2"
    ;;
  claude-token)
    # Claude Code's sign-in, run in the engine image (no Mac needed): it prints a link, you open
    # it in any browser (the phone's), sign in with the account that has the Pro/Max plan, and
    # paste the code it shows back here. Then paste the token it prints; it goes into .env
    # (hidden as you type, never shown again) and the AI services restart with it.
    "${COMPOSE[@]}" --profile control run --rm --no-deps -e HOME=/tmp -e DISABLE_TELEMETRY=1 \
      --entrypoint claude api setup-token
    read -r -s -p "Paste the token it printed (hidden), then Enter: " tok; echo
    tok="${tok//[[:space:]]/}"
    [[ ${#tok} -ge 40 && "$tok" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "That is not a token: .env not changed."; exit 1; }
    if grep -q '^CLAUDE_CODE_OAUTH_TOKEN=' .env; then
      sed -i "s|^CLAUDE_CODE_OAUTH_TOKEN=.*|CLAUDE_CODE_OAUTH_TOKEN=${tok}|" .env
    else
      printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$tok" >> .env
    fi
    chmod 600 .env
    "${COMPOSE[@]}" --profile control up -d api reviewer jarvis
    # so Settings -> Claude plan and Jarvis show when it was connected (and when to renew)
    "${COMPOSE[@]}" exec -T postgres psql -q -U delta -d delta -c "INSERT INTO claude_connect \
      (status, message, requested_by, finished_at) VALUES ('done', 'Connected over SSH \
      (server.sh claude-token)', 'server.sh', now())" >/dev/null 2>&1 || true
    echo "Saved. Jarvis's health check (Jarvis screen: \"health\") should now say: Claude subscription."
    ;;
  *)
    sed -n '2,34p' "$0"
    exit 1
    ;;
esac

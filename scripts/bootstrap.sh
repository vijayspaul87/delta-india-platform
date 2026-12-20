#!/usr/bin/env bash
# Bring TradeArena up on a new machine (Mac or Linux) with one command:
#
#   git clone https://github.com/vijayspaul87/delta-india-platform.git && cd delta-india-platform
#   bash scripts/bootstrap.sh                 # add --user NAME to create your login too
#
# What it does (safe to run again; each step skips what is already done):
#   1. tools: git, uv (Python 3.12) and Docker; on a Mac it installs the missing ones with
#      Homebrew, on Linux it installs uv and tells you how to get Docker if it is missing
#   2. .env from .env.example, with random local database / Redis passwords and Web Push keys
#      made on this machine. It never writes, prints or asks for an API key: you put your Delta
#      (testnet) keys and any optional ones into .env yourself, then run it again
#   3. builds and starts everything: database, Redis, market data, the control API and web app,
#      Alerts, Jarvis, Autopilot, setups, reviewer, news; the trading agents only once a trade
#      key is in .env. It refuses a .env that points at production (testnet only)
#   4. waits until the services are healthy, creates your login if you passed --user NAME
#      (prints the TOTP secret once), lists the optional keys still empty, and how long it took
#
# A new SERVER restores from the off-site backup instead: infra/vps/recover.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
START=$(date +%s)

say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
ok()   { printf '    ok: %s\n' "$*"; }
warn() { printf '    \033[33m!! %s\033[0m\n' "$*"; }
die()  { printf '\n\033[31m%s\033[0m\n' "$*" >&2; exit 1; }

USER_NAME=""
NO_START=0
while (( $# )); do
  case "$1" in
    --user) USER_NAME="${2:-}"; [[ -n "$USER_NAME" ]] || die "usage: --user NAME"; shift 2 ;;
    --no-start) NO_START=1; shift ;;  # tools and .env only
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) die "unknown option: $1 (see --help)" ;;
  esac
done

OS="$(uname -s)"
[[ "$OS" == "Darwin" || "$OS" == "Linux" ]] || die "Mac or Linux only (found $OS)."

# ------------------------------------------------------------------ 1. tools
say "Tools"
if [[ "$OS" == "Darwin" ]]; then
  if ! command -v brew >/dev/null 2>&1; then
    echo "Installing Homebrew (it asks for your Mac password)..."
    /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [[ -x $b ]] && eval "$($b shellenv)"; done
  fi
  command -v git >/dev/null 2>&1 || brew install git
  command -v uv >/dev/null 2>&1 || brew install uv
  if ! command -v docker >/dev/null 2>&1 && [[ ! -d /Applications/Docker.app ]]; then
    brew install --cask docker
  fi
  if ! docker info >/dev/null 2>&1; then
    echo "Starting Docker Desktop (the first start takes a minute; accept its prompts)..."
    open -a Docker || true
  fi
else
  command -v git >/dev/null 2>&1 || die "Install git first (e.g. sudo apt-get install -y git)."
  if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | sh  # uv's official installer, into ~/.local/bin
    export PATH="$HOME/.local/bin:$PATH"
  fi
  command -v docker >/dev/null 2>&1 || die "Install Docker first: https://docs.docker.com/engine/install/ (a server: bash infra/vps/provision.sh)"
fi
for _ in $(seq 1 90); do docker info >/dev/null 2>&1 && break; sleep 2; done
docker info >/dev/null 2>&1 || die "Docker is not running. Start it (or add yourself to the docker group), then run this again."
docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is missing (docker compose version)."
ok "$(git --version)"
ok "$(uv --version)"
ok "$(docker --version)"

say "Python 3.12 and the project's packages (for the admin and test commands)"
uv python install 3.12 >/dev/null
uv sync --quiet
ok "installed into .venv"

# ------------------------------------------------------------------ 2. .env
say ".env (your keys stay on this machine; nothing here prints them)"
umask 077
if [[ ! -f .env ]]; then
  cp .env.example .env
  ok "created .env from .env.example"
fi
chmod 600 .env
envval() { grep -E "^$1=" .env | tail -1 | cut -d= -f2- || true; }
setval() {  # set KEY=VALUE in .env without sed -i (works the same on Mac and Linux)
  local key="$1" value="$2" tmp
  tmp="$(mktemp)"
  if grep -qE "^${key}=" .env; then
    awk -v k="$key" -v v="$value" 'BEGIN{FS=OFS="="} $1==k && !done {print k"="v; done=1; next} {print}' .env > "$tmp"
  else
    cat .env > "$tmp"; printf '%s=%s\n' "$key" "$value" >> "$tmp"
  fi
  cat "$tmp" > .env && rm -f "$tmp"
}
for key in POSTGRES_PASSWORD REDIS_PASSWORD; do
  cur="$(envval "$key")"
  if [[ -z "$cur" || "$cur" == "change-me-local-only" ]]; then
    setval "$key" "$(openssl rand -hex 24)"
    ok "$key: made a random one"
  else
    ok "$key: already set"
  fi
done
if [[ -z "$(envval VAPID_PRIVATE_KEY)" ]]; then  # Web Push keys for phone alerts, made here
  keys="$(uv run --quiet python -m api.admin vapid | grep -E '^VAPID_(PRIVATE|PUBLIC)_KEY=')"
  setval VAPID_PRIVATE_KEY "$(sed -n 's/^VAPID_PRIVATE_KEY=//p' <<<"$keys")"
  setval VAPID_PUBLIC_KEY "$(sed -n 's/^VAPID_PUBLIC_KEY=//p' <<<"$keys")"
  ok "Web Push keys: made new ones"
fi
grep -qE '^DELTA_ENV=production' .env && die "Refusing: .env points at production. This script is for testnet only."
ok "testnet ($(envval DELTA_ENV | sed 's/^$/default/'))"

missing=()
for k in DELTA_READ_API_KEY DELTA_READ_API_SECRET; do [[ -n "$(envval "$k")" ]] || missing+=("$k"); done
if (( ${#missing[@]} )); then
  warn "Needed for market data: put your Delta testnet read key into .env: ${missing[*]}"
fi

(( NO_START )) && { say "Done (--no-start): tools and .env are ready."; exit 0; }

# ------------------------------------------------------------------ 3. start
COMPOSE=(docker compose -f infra/docker-compose.yml --env-file .env)
PROFILES=(--profile control)
if [[ -n "$(envval DELTA_TRADE_API_KEY)" ]]; then
  PROFILES+=(--profile trading)
  ok "trade key present: the trading agents start too"
else
  warn "No DELTA_TRADE_API_KEY: trading agents stay off (add the testnet trade key, run again)"
fi
say "Building and starting (the first build takes several minutes)"
if ! "${COMPOSE[@]}" "${PROFILES[@]}" up -d --build --wait --wait-timeout 300; then
  running="$("${COMPOSE[@]}" "${PROFILES[@]}" ps --status running -q | wc -l | tr -d ' ')"
  (( running > 0 )) || die "Could not start the app (see the messages above; a download refused
with \"429 Too Many Requests\" means Docker Hub's limit: wait a while or run: docker login)."
  warn "$running services run, some are not healthy yet; see: bash scripts/local.sh status"
fi

# ------------------------------------------------------------------ 4. login, summary
if [[ -n "$USER_NAME" ]]; then
  say "Your login"
  "${COMPOSE[@]}" --profile control run --rm --no-deps api python -m api.admin add-user "$USER_NAME" \
    || warn "Could not create $USER_NAME (it may exist already: bash scripts/local.sh admin list-users)"
fi

optional=()
for k in ANTHROPIC_API_KEY MATTERMOST_WEBHOOK_URL NTFY_TOPIC HEALTHCHECKS_URL TUNNEL_TOKEN; do
  grep -qE "^${k}=" .env.example && [[ -z "$(envval "$k")" ]] && optional+=("$k")
done
say "Up in $(( $(date +%s) - START )) s"
cat <<MSG
    Web app:  http://localhost:8000/app/
    Status:   bash scripts/local.sh status        Logs: bash scripts/local.sh logs api
    Stop:     bash scripts/local.sh down          (data is kept)
MSG
[[ -n "$USER_NAME" ]] || echo "    Login:    bash scripts/bootstrap.sh --user NAME   (or: bash scripts/local.sh add-user NAME)"
(( ${#optional[@]} )) && echo "    Optional keys still empty in .env (each turns a feature on): ${optional[*]}"
exit 0

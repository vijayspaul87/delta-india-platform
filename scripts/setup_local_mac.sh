#!/usr/bin/env bash
# One-time local setup on macOS for the Delta India platform (Delta demo / testnet).
#
#   bash scripts/setup_local_mac.sh
#
# Installs (only what is missing): Homebrew, git, uv (Python tooling), Docker Desktop.
# Then installs Python dependencies and creates .env with random local DB/Redis passwords.
# It never touches your API keys: you paste those into .env yourself.
# Safe to run again.
set -euo pipefail

cd "$(dirname "$0")/.."
say()  { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
ok()   { printf '    ok: %s\n' "$*"; }
warn() { printf '    \033[33m!! %s\033[0m\n' "$*"; }

[[ "$(uname -s)" == "Darwin" ]] || { echo "This script is for macOS."; exit 1; }

say "Homebrew"
if ! command -v brew >/dev/null 2>&1; then
  echo "Installing Homebrew (it will ask for your Mac password)..."
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  if [[ -x /opt/homebrew/bin/brew ]]; then eval "$(/opt/homebrew/bin/brew shellenv)"; fi
  if [[ -x /usr/local/bin/brew ]]; then eval "$(/usr/local/bin/brew shellenv)"; fi
fi
ok "$(brew --version | head -1)"

say "git"
command -v git >/dev/null 2>&1 || brew install git
ok "$(git --version)"

say "uv (Python package manager; it also installs Python 3.12 for this project)"
command -v uv >/dev/null 2>&1 || brew install uv
ok "$(uv --version)"

say "Docker Desktop"
if ! [[ -d /Applications/Docker.app ]] && ! command -v docker >/dev/null 2>&1; then
  brew install --cask docker
fi
if ! docker info >/dev/null 2>&1; then
  echo "Starting Docker Desktop (first start can take a minute; accept its prompts)..."
  open -a Docker || true
  for _ in $(seq 1 90); do docker info >/dev/null 2>&1 && break; sleep 2; done
fi
if docker info >/dev/null 2>&1; then
  ok "$(docker --version)"
  ok "$(docker compose version)"
else
  warn "Docker is not running yet. Open the Docker app, finish its setup, then run this script again."
fi

say "Python dependencies"
uv python install 3.12
uv sync
ok "installed into .venv"

say ".env"
if [[ ! -f .env ]]; then
  cp .env.example .env
  ok "created .env from .env.example"
fi
set_if_placeholder() {  # key: replace value only if empty or still the example placeholder
  local key="$1" value="$2" current
  current="$(grep -E "^${key}=" .env | head -1 | cut -d= -f2- || true)"
  if [[ -z "$current" || "$current" == "change-me-local-only" ]]; then
    if grep -qE "^${key}=" .env; then
      sed -i '' "s|^${key}=.*|${key}=${value}|" .env
    else
      echo "${key}=${value}" >> .env
    fi
    ok "set ${key} (random)"
  else
    ok "${key} already set"
  fi
}
set_if_placeholder POSTGRES_PASSWORD "$(openssl rand -hex 24)"
set_if_placeholder REDIS_PASSWORD "$(openssl rand -hex 24)"
chmod 600 .env

missing=()
for k in DELTA_READ_API_KEY DELTA_READ_API_SECRET; do
  v="$(grep -E "^${k}=" .env | head -1 | cut -d= -f2- || true)"
  [[ -n "$v" ]] || missing+=("$k")
done
if (( ${#missing[@]} )); then
  warn "Add your demo (testnet) read key to .env: ${missing[*]}"
else
  ok "demo read key present"
fi

say "Unit tests (no network needed)"
uv run pytest -q

cat <<'MSG'

Setup done. Next:
  1. Check the demo exchange connection:   uv run python -m engine.scripts.phase1_smoke
  2. Start the full local stack:           bash scripts/local.sh up
  3. See status / logs:                    bash scripts/local.sh status   |   bash scripts/local.sh logs
MSG

#!/usr/bin/env bash
# Every check a change must pass, in order (the "done" gate in .claude/skills/ship).
# Runs without Docker: it uses DELTA_TEST_PG_DSN / DELTA_TEST_REDIS_URL when set, or starts the
# throwaway Postgres (port 5433) and Redis (port 6390) of a Claude cloud session.
#
#   bash scripts/check.sh            python: ruff, format, mypy, pytest
#   bash scripts/check.sh web        + web: tsc, eslint, vitest, build
#   bash scripts/check.sh all        + browser tests (desktop and android) on the fresh build
#   bash scripts/check.sh e2e        browser tests only (rebuilds first: e2e serves web/dist)
set -euo pipefail
cd "$(dirname "$0")/.."
what="${1:-python}"

services() {
  if [[ -z "${DELTA_TEST_PG_DSN:-}" ]]; then
    local pgdata=/var/lib/postgresql/e2edata pgctl=/usr/lib/postgresql/16/bin/pg_ctl
    if [[ -d $pgdata && -x $pgctl ]]; then
      su postgres -c "$pgctl -D $pgdata status" >/dev/null 2>&1 \
        || su postgres -c "$pgctl -D $pgdata -o '-p 5433 -k /tmp' -l /var/lib/postgresql/e2e.log start" >/dev/null
      export DELTA_TEST_PG_DSN="postgresql://postgres@localhost:5433/e2e"
    fi
  fi
  if [[ -z "${DELTA_TEST_REDIS_URL:-}" ]] && command -v redis-server >/dev/null; then
    redis-cli -p 6390 ping >/dev/null 2>&1 \
      || (cd /tmp && redis-server --port 6390 --daemonize yes --save '' >/dev/null)
    export DELTA_TEST_REDIS_URL="redis://localhost:6390/0"
  fi
  [[ -n "${DELTA_TEST_PG_DSN:-}" ]] || echo "note: no DELTA_TEST_PG_DSN: integration tests skip"
}

step() { echo; echo "== $*"; }

python_checks() {
  step "ruff";   uv run ruff check .          # same as CI (notebooks are excluded in pyproject)
  step "format"; uv run ruff format --check .
  step "mypy";   uv run mypy
  step "shellcheck"; uvx --from shellcheck-py shellcheck scripts/*.sh infra/vps/*.sh
  step "pytest"; uv run pytest -q
  step "pip-audit"
  uv export --format requirements-txt --no-hashes --no-emit-project > /tmp/check-req.txt
  uv run pip-audit -r /tmp/check-req.txt
}

web_checks() {
  step "tsc";    (cd web && npx tsc --noEmit)
  step "eslint"; (cd web && npx eslint .)
  step "vitest"; (cd web && npx vitest run)
  step "build";  (cd web && npx vite build)  # tsc ran first
}

e2e() {
  step "e2e desktop"; (cd web && npx playwright test --trace off --project=desktop)
  # android then iphone on one server, in the same order as CI (state carries over)
  step "e2e phones"; (cd web && npx playwright test --trace off --project=android --project=iphone)
}

services
case "$what" in
  python) python_checks ;;
  web)    python_checks; web_checks ;;
  all)    python_checks; web_checks; e2e ;;
  e2e)    step "build"; (cd web && npm run build); e2e ;;
  *) echo "usage: bash scripts/check.sh [python|web|all|e2e]"; exit 2 ;;
esac
echo; echo "ALL CHECKS PASSED ($what)"

#!/usr/bin/env bash
# Bring TradeArena back on a NEW server from the nightly off-site backup (docs/SERVER_RUNBOOK.md
# §11). As root on a fresh Ubuntu 24.04 VPS:
#
#   git clone https://github.com/vijayspaul87/delta-india-platform.git /root/ta-setup
#   ADMIN_IP=<your home IP> bash /root/ta-setup/infra/vps/recover.sh
#
# It sets the server up (infra/vps/provision.sh), asks for the backup password and storage key
# (from your password manager; typing is hidden), restores .env, the database and Mattermost
# from the latest backup, starts everything and prints what is left to do by hand.
# SNAPSHOT=<id> picks an older backup (list them: restic snapshots).
#
#   bash infra/vps/recover.sh --check
# On the CURRENT server: proves the latest backup can be restored (downloads it to a temp folder,
# checks the database dumps and .env, deletes it). Changes nothing except installing the latest
# backup script and the weekly check below. Run it after changing the backup settings.
#
#   recover.sh --check --notify
# The same, and the result goes to Mattermost (green when OK, critical when not, warning when
# the latest backup is over 2 days old). Runs weekly from tradearena-backup-check.timer
# (Sunday 09:30 IST), installed by provision.sh and by --check.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root."; exit 1; }
here="$(cd "$(dirname "$0")" && pwd)"
app=/opt/tradearena/delta-india-platform
repo=https://github.com/vijayspaul87/delta-india-platform.git
conf=/etc/tradearena/backup.env
check=false
notify=false
[[ "${1:-}" == "--check" ]] && check=true
[[ "${2:-}" == "--notify" ]] && notify=true
work=""
reason=""
step="start"

# Post an alert to the app's alert stream (the Alert agent sends it to Mattermost).
send() {
  $notify || return 0
  # shellcheck disable=SC2016  # expands inside the redis container
  dc exec -T redis sh -c \
    'redis-cli -a "$REDIS_PASSWORD" --no-auth-warning XADD alerts MAXLEN "~" 100000 "*" kind "$1" data "$2" >/dev/null' \
    sh "$1" "$2" || echo "(could not post the result to Mattermost)"
}
fail() { reason="$1"; echo "FAIL: $1"; exit 1; }
finish() {
  local rc=$?
  [[ -n "$work" ]] && rm -rf "$work"
  if $check && [[ $rc -ne 0 ]]; then
    send backup.failed "$(jq -cn --arg r "${reason:-failed at: $step}" \
      '{severity: "critical", title: "Backup check FAILED", problem: $r,
        fix: "as root: bash /opt/tradearena/delta-india-platform/infra/vps/recover.sh --check"}')"
  fi
}
trap finish EXIT

# docker compose as the tradearena user, in the app folder.
dc() { runuser -u tradearena -- env -C "$app" docker compose -f infra/docker-compose.yml --env-file .env "$@"; }
psql_delta() { dc exec -T postgres psql -q -U delta -d delta -v ON_ERROR_STOP=1 "$@"; }

if $check; then
  # From the checkout: install the latest backup script and the weekly check. (The timer runs
  # the installed copy, which has no backup.sh next to it.)
  if [[ -f "$here/backup.sh" ]]; then
    echo "== backup script and weekly check: install the latest"
    install -m 750 "$here/backup.sh" /usr/local/sbin/tradearena-backup
    bash "$here/backup-check-timer.sh"
  fi
else
  echo "== 1/6 server setup (updates, firewall, Docker, tradearena user, backup + deployer timers)"
  bash "$here/provision.sh"
fi

echo "== 2/6 backup storage"
if ! grep -qE '^RESTIC_PASSWORD=.+' "$conf"; then
  $check && fail "backups are not configured: fill $conf (runbook §6)"
  echo "Enter the values from your password manager (the old server's $conf)."
  read -r -p "  RESTIC_REPOSITORY (e.g. b2:<bucket>:tradearena): " r_repo
  read -r -p "  B2_ACCOUNT_ID (keyID): " r_id
  read -r -s -p "  B2_ACCOUNT_KEY (applicationKey, hidden): " r_key; echo
  read -r -s -p "  RESTIC_PASSWORD (hidden): " r_pw; echo
  ( umask 077
    printf 'RESTIC_REPOSITORY=%q\nRESTIC_PASSWORD=%q\nB2_ACCOUNT_ID=%q\nB2_ACCOUNT_KEY=%q\n' \
      "$r_repo" "$r_pw" "$r_id" "$r_key" > "$conf" )
  unset r_key r_pw
fi
set -a
# shellcheck disable=SC1090
. "$conf"
set +a
work=$(mktemp -d /var/tmp/tradearena-restore.XXXXXX)
chmod 700 "$work"
step="reading the backup storage (restic / Backblaze)"
restic snapshots --tag tradearena --latest 3
snap="${SNAPSHOT:-latest}"
step="downloading the latest backup"
restic restore "$snap" --tag tradearena --target "$work" >/dev/null
dump=$(find "$work" -name delta.dump | head -1)
[[ -n "$dump" ]] || fail "no delta.dump in backup $snap"
src=$(dirname "$dump")
[[ -s "$src/app.env" ]] || fail "no app.env in backup $snap"
echo "Backup $snap: database $(du -h "$dump" | cut -f1)$([[ -f $src/mattermost.dump ]] && echo ', Mattermost')$([[ -f $src/mattermost-config.json ]] && echo ', Mattermost settings'), .env"

if $check; then
  [[ -f "$app/.env" ]] || fail "no $app/.env here: --check runs on the current server"
  step="reading the database dumps"
  tables=""
  for f in delta mattermost; do
    [[ -f "$src/$f.dump" ]] || continue
    n=$(dc exec -T postgres pg_restore --list < "$src/$f.dump" | grep -c "TABLE DATA" || true)
    [[ "$n" -gt 0 ]] || fail "$f.dump has no tables"
    echo "$f.dump: $n tables, readable."
    tables="$tables${tables:+, }$f $n"
  done
  grep -qE '^POSTGRES_PASSWORD=.+' "$src/app.env" || fail "app.env has no POSTGRES_PASSWORD"
  echo "OK: this backup can rebuild the server (infra/vps/recover.sh on a new VPS)."
  step="listing the backups"
  latest=$(restic snapshots --tag tradearena --json | jq -r 'map(.time) | max')
  age_h=$(( ($(date +%s) - $(date -d "$latest" +%s)) / 3600 ))
  count=$(restic snapshots --tag tradearena --json | jq length)
  sev=info title="Backup check OK"
  if [[ $age_h -gt 48 ]]; then
    sev=important title="Backup check: latest backup is $((age_h / 24)) days old"
  fi
  send backup.ok "$(jq -cn --arg sev "$sev" --arg t "$title" \
    --arg latest "$(date -d "$latest" '+%Y-%m-%d %H:%M %Z') (${age_h} h ago)" \
    --arg size "$(du -h "$dump" | cut -f1)" --arg tables "$tables" --arg count "$count" \
    --arg mm "$([[ -f $src/mattermost-config.json ]] && echo yes || echo no)" \
    '{severity: $sev, title: $t, latest_backup: $latest, database: $size, tables: $tables,
      mattermost_settings: $mm, backups_kept: $count, restorable: "yes"}')"
  exit 0
fi

echo "== 3/6 app and .env"
[[ -d "$app/.git" ]] || runuser -u tradearena -- git clone -q "$repo" "$app"
if [[ -f "$app/.env" ]]; then
  echo "$app/.env exists: kept (delete it first to use the backup's)."
else
  install -o tradearena -g tradearena -m 600 "$src/app.env" "$app/.env"
fi

echo "== 4/6 database"
runuser -u tradearena -- env -C "$app" bash scripts/server.sh prepare-db
tables=$(psql_delta -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")
if [[ "$tables" -gt 0 ]]; then
  echo "The database already has $tables tables: not restored (this is not a fresh server)."
else
  psql_delta -c "SELECT timescaledb_pre_restore();" >/dev/null
  # "already exists" notices for the timescaledb extension are expected.
  dc exec -T postgres pg_restore -U delta -d delta --no-comments < "$dump" 2> "$work/restore.log" || true
  psql_delta -c "SELECT timescaledb_post_restore();" >/dev/null
  grep -v "already exists\|errors ignored on restore\|while PROCESSING TOC\|from TOC entry\|^Command was" \
    "$work/restore.log" | grep -i "error" && echo "(errors above: check before trading)" || true
  echo "Restored: $(psql_delta -tAc "SELECT count(*) FROM users") logins, $(psql_delta -tAc \
    "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'") tables."
fi
if [[ -f "$src/mattermost.dump" ]] && grep -qE '^MATTERMOST_DB_PASSWORD=.+' "$app/.env"; then
  mm=$(dc exec -T postgres psql -U delta -d mattermost -tAc \
    "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")
  if [[ "$mm" -gt 0 ]]; then
    echo "Mattermost database already has tables: not restored."
  else
    dc exec -T postgres pg_restore -U delta -d mattermost --no-comments < "$src/mattermost.dump" \
      2> "$work/mm-restore.log" || true
    echo "Mattermost restored."
  fi
fi

echo "== 5/6 start"
runuser -u tradearena -- env -C "$app" bash scripts/server.sh up
if [[ -f "$src/mattermost-config.json" ]] && [[ -n "$(dc ps -q mattermost 2>/dev/null)" ]]; then
  dc cp "$src/mattermost-config.json" mattermost:/mattermost/config/config.json
  dc restart mattermost >/dev/null
  echo "Mattermost settings restored."
fi

echo "== 6/6 left to do by hand"
ip=$(curl -fsS4 --max-time 5 https://api.ipify.org || echo "<this server's IP>")
cat <<EOF
1. Delta Exchange India -> API keys: change the IP whitelist of BOTH keys (read + trade) to
   $ip. Until then the app shows Delta errors (no orders can go out).
2. Cloudflare Zero Trust -> Networks -> Tunnels -> your tunnel: it should show this server as
   the connector. If the old server is still listed and alive, shut it down (two connectors
   = random 502s).
3. Open https://tradearena.co.in, sign in (same login, passkeys and authenticator), check the
   header and Positions. Reconciliation re-reads open orders and positions from Delta.
4. bash scripts/server.sh status  (as tradearena: sudo -iu tradearena, cd $app)
5. sudo /usr/local/sbin/tradearena-backup  (first backup from this server)
6. Optional: GitHub token for CI state in /etc/tradearena/deployer.env (runbook §9).
Lost: anything after the backup used (nightly, 02:30), Grafana's history, Mattermost file
uploads. Prices and candles refill from Delta.
EOF

#!/usr/bin/env bash
# Nightly backup: dump the TradeArena and Mattermost databases, Mattermost's settings and the
# app's .env, encrypt with restic and send them off the server. Keeps 14 daily, 8 weekly and 12 monthly copies.
# Installed as /usr/local/sbin/tradearena-backup by infra/vps/provision.sh; run as root.
set -euo pipefail
set -a
# shellcheck disable=SC1091
. /etc/tradearena/backup.env
set +a
[[ -n "${RESTIC_REPOSITORY:-}" && -n "${RESTIC_PASSWORD:-}" ]] || {
  echo "Backup not configured: fill /etc/tradearena/backup.env"; exit 1; }
app=/opt/tradearena/delta-india-platform
work=$(mktemp -d /var/tmp/tradearena-backup.XXXXXX)
trap 'rm -rf "$work"' EXIT
chmod 700 "$work"

restic snapshots >/dev/null 2>&1 || restic init
docker compose -f "$app/infra/docker-compose.yml" --env-file "$app/.env" exec -T postgres \
  pg_dump -U delta -d delta --format=custom > "$work/delta.dump"
has_mm=$(docker compose -f "$app/infra/docker-compose.yml" --env-file "$app/.env" exec -T postgres \
  psql -U delta -d delta -tAc "SELECT 1 FROM pg_database WHERE datname = 'mattermost'" || true)
if [[ "$has_mm" == *1* ]]; then
  docker compose -f "$app/infra/docker-compose.yml" --env-file "$app/.env" exec -T postgres \
    pg_dump -U delta -d mattermost --format=custom > "$work/mattermost.dump"
fi
# Mattermost's System Console settings live in a file, not in its database.
if [[ -n "$(docker compose -f "$app/infra/docker-compose.yml" --env-file "$app/.env" ps -q mattermost 2>/dev/null)" ]]; then
  docker compose -f "$app/infra/docker-compose.yml" --env-file "$app/.env" \
    cp mattermost:/mattermost/config/config.json "$work/mattermost-config.json"
fi
cp "$app/.env" "$work/app.env"
restic backup --tag tradearena "$work"
restic forget --tag tradearena --keep-daily 14 --keep-weekly 8 --keep-monthly 12 --prune
restic check --read-data-subset=1/20
echo "backup ok: $(du -h "$work/delta.dump" | cut -f1) database dump"

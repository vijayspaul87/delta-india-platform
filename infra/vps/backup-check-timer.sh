#!/usr/bin/env bash
# Weekly backup check: every Sunday 09:30 IST the latest backup is downloaded and checked
# (infra/vps/recover.sh --check --notify) and the result is posted to Mattermost.
# Run as root; called by provision.sh and by `recover.sh --check`. Re-runnable.
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root."; exit 1; }
here="$(cd "$(dirname "$0")" && pwd)"
# Root runs an installed copy, never the checkout itself (tradearena can write the checkout).
install -m 750 "$here/recover.sh" /usr/local/sbin/tradearena-backup-check
cat > /etc/systemd/system/tradearena-backup-check.service <<'UNIT'
[Unit]
Description=TradeArena weekly backup check (result to Mattermost)
After=docker.service network-online.target
Wants=network-online.target
ConditionPathExists=/opt/tradearena/delta-india-platform/.env
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/tradearena-backup-check --check --notify
TimeoutStartSec=1h
UNIT
cat > /etc/systemd/system/tradearena-backup-check.timer <<'UNIT'
[Unit]
Description=TradeArena weekly backup check
[Timer]
OnCalendar=Sun *-*-* 09:30:00 Asia/Kolkata
Persistent=true
RandomizedDelaySec=5m
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now tradearena-backup-check.timer
echo "Weekly backup check: $(systemctl show tradearena-backup-check.timer -p NextElapseUSecRealtime --value 2>/dev/null || echo scheduled)"

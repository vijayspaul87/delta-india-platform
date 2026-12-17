#!/usr/bin/env bash
# One-time (re-runnable) setup of a fresh Ubuntu 24.04 VPS for TradeArena. Run as root:
#   sudo bash infra/vps/provision.sh
# What it does (docs/SERVER_RUNBOOK.md explains each step):
#   - security updates now and automatically from now on
#   - firewall: everything in is blocked except SSH (from ADMIN_IP if given); the app is
#     reached only through the Cloudflare Tunnel, which connects out
#   - fail2ban against SSH guessing; SSH keys only (no passwords, no root login)
#   - Docker Engine + Compose plugin from Docker's own repository
#   - a `tradearena` user (in the docker group) owning /opt/tradearena
#   - restic + a nightly encrypted, off-site backup timer (configure /etc/tradearena/backup.env)
# Optional environment: ADMIN_IP=1.2.3.4 (only this address may SSH in).
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root (sudo)."; exit 1; }
# shellcheck disable=SC1091
. /etc/os-release
[[ "${ID}" == "ubuntu" && "${VERSION_ID}" == "24.04" ]] || echo "Warning: tested on Ubuntu 24.04, this is ${PRETTY_NAME}."
here="$(cd "$(dirname "$0")" && pwd)"

echo "== packages and automatic security updates"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get upgrade -yq
apt-get install -yq ca-certificates curl gnupg ufw fail2ban unattended-upgrades restic git jq
dpkg-reconfigure -f noninteractive unattended-upgrades

echo "== SSH: keys only, no root login"
install -d -m 755 /etc/ssh/sshd_config.d
cat > /etc/ssh/sshd_config.d/10-tradearena.conf <<'CONF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin prohibit-password
CONF
if [[ -z "$(find /root/.ssh /home -name authorized_keys -size +0 2>/dev/null | head -1)" ]]; then
  echo "WARNING: no SSH key found in any authorized_keys; add yours before logging out."
fi
systemctl reload ssh || systemctl reload sshd || true

echo "== firewall: deny everything in except SSH"
ufw --force reset >/dev/null
ufw default deny incoming
ufw default allow outgoing
if [[ -n "${ADMIN_IP:-}" ]]; then
  ufw allow from "${ADMIN_IP}" to any port 22 proto tcp
else
  ufw limit 22/tcp
fi
ufw --force enable
systemctl enable --now fail2ban

echo "== Docker"
if ! command -v docker >/dev/null; then
  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
  chmod a+r /etc/apt/keyrings/docker.asc
  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu ${VERSION_CODENAME} stable" \
    > /etc/apt/sources.list.d/docker.list
  apt-get update -q
  apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
fi
# Docker publishes container ports past ufw; ours bind to 127.0.0.1 only (infra/docker-compose.yml).
systemctl enable --now docker

echo "== tradearena user and folders"
id tradearena >/dev/null 2>&1 || useradd -m -s /bin/bash tradearena
usermod -aG docker tradearena
install -d -o tradearena -g tradearena -m 750 /opt/tradearena
install -d -o root -g root -m 700 /etc/tradearena

echo "== nightly encrypted backup (restic)"
install -m 750 "${here}/backup.sh" /usr/local/sbin/tradearena-backup
# `ta`: the server commands in one word / a numbered menu (SSH from a phone)
install -m 755 "${here}/ta.sh" /usr/local/bin/ta
if [[ ! -f /etc/tradearena/backup.env ]]; then
  cat > /etc/tradearena/backup.env <<'CONF'
# Off-site backup target and password (docs/SERVER_RUNBOOK.md, step 6). Keep a copy of
# RESTIC_PASSWORD somewhere safe: without it the backups cannot be read.
# Backblaze B2: RESTIC_REPOSITORY=b2:<bucket>:tradearena with the bucket's application key.
# RESTIC_PASSWORD: make one with `openssl rand -base64 32` and keep a copy off the server.
RESTIC_REPOSITORY=
RESTIC_PASSWORD=
B2_ACCOUNT_ID=
B2_ACCOUNT_KEY=
# or S3-compatible storage (RESTIC_REPOSITORY=s3:https://<endpoint>/<bucket>):
AWS_ACCESS_KEY_ID=
AWS_SECRET_ACCESS_KEY=
CONF
  chmod 600 /etc/tradearena/backup.env
fi
cat > /etc/systemd/system/tradearena-backup.service <<'UNIT'
[Unit]
Description=TradeArena nightly backup
After=docker.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/tradearena-backup
UNIT
cat > /etc/systemd/system/tradearena-backup.timer <<'UNIT'
[Unit]
Description=TradeArena nightly backup
[Timer]
OnCalendar=*-*-* 02:30:00
Persistent=true
RandomizedDelaySec=10m
[Install]
WantedBy=timers.target
UNIT

echo "== deployer for the app's Deploy button (Settings -> Deployments)"
# Runs as tradearena in the checkout every 30 s: git fetch with the read-only deploy key,
# reports to the database, runs deploy requests (engine/scripts/deployer.py). Optional
# read-only GitHub token for CI state: /etc/tradearena/deployer.env (runbook step 8).
if [[ ! -f /etc/tradearena/deployer.env ]]; then
  cat > /etc/tradearena/deployer.env <<'CONF'
# Optional: a fine-grained GitHub token, this repository only, read-only
# (Actions: read, Commit statuses: read, Contents: read). With it, the Deploy button shows CI
# state and only deploys commits whose CI passed.
GITHUB_TOKEN=
# DEPLOY_REQUIRE_CI=true
CONF
  chmod 600 /etc/tradearena/deployer.env
fi
cat > /etc/systemd/system/tradearena-deployer.service <<'UNIT'
[Unit]
Description=TradeArena deployer (Deploy button)
After=docker.service network-online.target
Wants=network-online.target
ConditionPathExists=/opt/tradearena/delta-india-platform/.env
[Service]
Type=oneshot
User=tradearena
Group=tradearena
WorkingDirectory=/opt/tradearena/delta-india-platform
EnvironmentFile=-/etc/tradearena/deployer.env
Environment=PYTHONDONTWRITEBYTECODE=1
ExecStart=/usr/bin/python3 -m engine.scripts.deployer tick
TimeoutStartSec=30min
UNIT
cat > /etc/systemd/system/tradearena-deployer.timer <<'UNIT'
[Unit]
Description=TradeArena deployer every 30 s
[Timer]
OnActiveSec=10s
OnBootSec=2min
OnUnitInactiveSec=30s
AccuracySec=5s
[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload
systemctl enable --now tradearena-backup.timer
systemctl enable --now tradearena-deployer.timer
bash "${here}/backup-check-timer.sh"

echo
echo "Done. Next: docs/SERVER_RUNBOOK.md step 3 (clone the repo as the tradearena user)."

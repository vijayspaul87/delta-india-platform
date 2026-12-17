#!/usr/bin/env bash
# `ta`: the server's commands in one short word, for SSH from a phone (Termius) or a laptop.
# Installed by provision.sh as /usr/local/bin/ta. Works as root or as tradearena: app commands
# always run as the tradearena user in the app folder (scripts/server.sh refuses otherwise).
#
#   ta                 a numbered menu (tap a number)
#   ta status          containers, agent health, TESTNET / LIVE
#   ta logs [svc]      follow a service's logs (Ctrl-C stops), e.g. ta logs api
#   ta strategies      each strategy's state and open trades
#   ta errors          refused / failed order actions and why, open SL / TP orders
#   ta report [h]      market data check (default 24 h)
#   ta deployer        what the Deploy button last did
#   ta update          git pull, rebuild, restart (asks first)
#   ta backup          run the nightly backup now
#   ta host            disk, memory, load, uptime
#   ta kill            KILL SWITCH: cancel all orders, close all positions
#   ta <anything>      passed to scripts/server.sh (see the top of that file)
set -euo pipefail

APP=/opt/tradearena/delta-india-platform
USER_NAME=tradearena

# run scripts/server.sh as the app user, in the app folder
app() {
  local q
  q=$(printf ' %q' "$@")
  if [[ "$(whoami)" == "$USER_NAME" ]]; then
    (cd "$APP" && bash scripts/server.sh "$@")
  else
    sudo -iu "$USER_NAME" bash -c "cd $APP && bash scripts/server.sh${q}"
  fi
}

host() {
  echo "== $(hostname) · up $(uptime -p | sed 's/^up //')"
  echo "== load: $(cut -d' ' -f1-3 /proc/loadavg)"
  echo "== memory"
  free -h
  echo "== disk"
  df -h / /opt 2>/dev/null | awk '!seen[$0]++'
}

menu() {
  local items=(
    "status      containers + agent health"
    "logs        follow a service's logs"
    "strategies  strategy state + open trades"
    "errors      failed / refused orders + why"
    "report      market data check (24 h)"
    "deployer    last deploy"
    "update      pull, rebuild, restart"
    "backup      run the backup now"
    "host        disk, memory, load"
    "kill        KILL SWITCH"
  )
  echo "TradeArena on $(hostname)"
  local i
  for i in "${!items[@]}"; do printf '  %d) %s\n' $((i + 1)) "${items[$i]}"; done
  echo "  q) quit"
  local pick
  read -r -p "> " pick
  case "$pick" in
    1) app status ;;
    2)
      read -r -p "service [market_data] (api, risk, execution, setups, alerts, ...): " svc
      app logs "${svc:-market_data}"
      ;;
    3) app strategies ;;
    4) app errors ;;
    5) app report ;;
    6) app deployer ;;
    7) app update ;;
    8) app backup ;;
    9) host ;;
    10)
      # a typo-guard for a menu tap, not a code: the kill switch never needs step-up
      read -r -p "Cancel ALL orders and close ALL positions? (y/N) " yn
      [[ "$yn" == [yY] ]] && app kill "kill switch (ta menu)" || echo "Not done."
      ;;
    q | Q | "") ;;
    *) echo "No such item: $pick" ;;
  esac
}

case "${1:-}" in
  "") menu ;;
  host) host ;;
  -h | --help | help) sed -n '2,17p' "$0" | sed 's/^# \{0,1\}//' ;;
  *) app "$@" ;;
esac

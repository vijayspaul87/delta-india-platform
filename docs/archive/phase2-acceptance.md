# Phase 2 acceptance: market data

PLAN.md §12 criteria:
1. Runs 24 h without gaps.
2. Kill the WebSocket manually: the agent recovers and resyncs.
3. Stored candles match REST.

Run this on your own computer (its IP is whitelisted on your testnet read key).

## 1. Start the stack

One-time setup (installs Docker etc. and creates `.env` with local passwords):

```bash
git pull
bash scripts/setup_local_mac.sh
bash scripts/local.sh up
bash scripts/local.sh logs
```

Within a minute you should see `ws connected ws=public n=1` and `ws connected ws=private n=1`.
If the private feed logs `ws auth failed` or a subscription error, send me the log line.
Press Ctrl-C to stop following the logs (the agent keeps running).

## 2. Check health

```bash
bash scripts/local.sh status
```

`public_connected` and `private_connected` should be `true`, `stale_symbols` empty and
`books_ready` all `true`. Keep the Mac awake (System Settings → Battery/Energy: prevent
sleep, or run `caffeinate -dims` in a spare terminal) for the 24-hour run.

## 3. Kill the connection (criterion 2)

Turn off Wi-Fi (or unplug the network) for about 60 seconds, then turn it back on. This
cuts the exchange connection while Postgres and Redis keep running.

Expected in the logs: `ws disconnected ... reason=heartbeat timeout` (up to 35 s after the
cut), then reconnect lines once the network is back. The outage appears in the report below as
`backfilled`.

## 4. After 24 hours, run the report (criteria 1 and 3)

```bash
bash scripts/local.sh report 24
```

It should end with `PHASE 2 DATA CHECK: PASS`: every closed candle stored, none differing
from REST, and every public feed outage closed and backfilled. Short outages (like the
Wi-Fi test) are expected and fine as long as they are backfilled.

Paste me the full report output.

## Stop

```bash
bash scripts/local.sh down
```

Data stays in the `pgdata` volume. Add `-v` only if you want to delete it.

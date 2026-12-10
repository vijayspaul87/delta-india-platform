# Phase 2 acceptance: market data

PLAN.md §12 criteria:
1. Runs 24 h without gaps.
2. Kill the WebSocket manually: the agent recovers and resyncs.
3. Stored candles match REST.

Run this on your own computer (its IP is whitelisted on your testnet read key).

## 1. Start the stack

`.env` needs (besides your testnet read key):

```
POSTGRES_PASSWORD=<any long random string>
REDIS_PASSWORD=<another long random string>
```

```bash
git pull
docker compose -f infra/docker-compose.yml --env-file .env up -d --build
docker compose -f infra/docker-compose.yml logs -f market_data
```

Within a minute you should see `ws connected ws=public n=1` and `ws connected ws=private n=1`.
If the private feed logs `ws auth failed` or a subscription error, send me the log line.

## 2. Watch health (optional)

```bash
docker compose -f infra/docker-compose.yml exec redis sh -c 'redis-cli -a "$REDIS_PASSWORD" --no-auth-warning get health:market_data'
```

`public_connected` and `private_connected` should be `true`, `stale_symbols` empty and
`books_ready` all `true`.

## 3. Kill the connection (criterion 2)

Turn off Wi-Fi (or unplug the network) for about 60 seconds, then turn it back on. This
cuts the exchange connection while Postgres and Redis keep running.

Expected in the logs: `ws disconnected ... reason=heartbeat timeout` (up to 35 s after the
cut), then reconnect lines once the network is back. The outage appears in the report below as
`backfilled`.

## 4. After 24 hours, run the report (criteria 1 and 3)

```bash
docker compose -f infra/docker-compose.yml run --rm market_data python -m engine.scripts.md_gap_report --hours 24
```

It should end with `PHASE 2 DATA CHECK: PASS`: every closed candle stored, none differing
from REST, and every public feed outage closed and backfilled. Short outages (like the
Wi-Fi test) are expected and fine as long as they are backfilled.

Paste me the full report output.

## Stop

```bash
docker compose -f infra/docker-compose.yml down
```

Data stays in the `pgdata` volume. Add `-v` only if you want to delete it.

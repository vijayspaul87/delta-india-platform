-- The exit scoreboard (engine/analysis/scoreboard.py; owner, 2026-12-27): every idea of the two paper
-- bots the self-improvement engine works on, replayed with each exit version side by side. Measured
-- only: nothing here opens a trade or changes a setting.
CREATE TABLE IF NOT EXISTS exit_ideas (
    id       BIGSERIAL PRIMARY KEY,
    strategy TEXT NOT NULL,
    symbol   TEXT NOT NULL,
    key      TEXT NOT NULL,          -- the candle it came from: one idea is counted once
    side     TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    entry    DOUBLE PRECISION NOT NULL,
    exits    JSONB NOT NULL,         -- the bot's own (bot.paper_exit_trail)
    at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    runs     JSONB NOT NULL DEFAULT '{}',  -- version -> [stop, best, last, exit, R after fees]
    upto     TIMESTAMPTZ,            -- candles read up to here
    done     BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (strategy, symbol, key)
);
CREATE INDEX IF NOT EXISTS exit_ideas_at ON exit_ideas (at);

-- the ideas already sent, so the board does not start empty (widestop.widen: the stop 4x as far)
INSERT INTO exit_ideas (strategy, symbol, key, side, entry, exits, at)
SELECT 'confluence_wide', p->>'symbol', split_part(p->>'id', ':', 3) || ':' || (p->>'side'),
       p->>'side', e, jsonb_build_object('stop0', (e - d * r)::text, 'atr', r::text, 'mult', 1.0,
       'after_r', 1.0, 'be_r', 0), ts
  FROM (SELECT ts, payload AS p, (payload->>'entry')::float8 AS e,
               4 * abs((payload->>'entry')::float8 - (payload->>'stop')::float8) AS r,
               CASE payload->>'side' WHEN 'buy' THEN 1 ELSE -1 END AS d
          FROM alert_log
         WHERE kind = 'signal.confluence' AND ts > now() - interval '180 days'
           AND payload->>'symbol' IS NOT NULL AND payload->>'id' IS NOT NULL
           AND payload->>'side' IN ('buy', 'sell') AND payload->>'entry' IS NOT NULL
           AND payload->>'stop' IS NOT NULL) x
 WHERE r > 0 AND e - d * r > 0
 ORDER BY ts
    ON CONFLICT DO NOTHING;
INSERT INTO exit_ideas (strategy, symbol, key, side, entry, exits, at)
SELECT 'conviction_4h', symbol, floor(extract(epoch FROM created_at) / 14400)::bigint::text,
       idea_side, entry::float8, exits, created_at
  FROM market_calls
 WHERE source = 'signal.strong' AND confidence = 'high' AND exits ? 'stop0'
   AND idea_side IN ('buy', 'sell') AND entry IS NOT NULL
 ORDER BY created_at
    ON CONFLICT DO NOTHING;

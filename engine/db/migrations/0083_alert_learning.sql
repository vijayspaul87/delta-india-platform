-- The alerts learn from their own results every day (engine/analysis/alertlearn.py; owner,
-- 2026-12-27), and STRONG alerts moved to a 4h stop with a trailing exit
-- (docs/strategies/strong_4h.md).

-- exits: a call without a fixed target (the paper bot's trail settings); r: its result after fees
ALTER TABLE market_calls ADD COLUMN IF NOT EXISTS exits JSONB;
ALTER TABLE market_calls ADD COLUMN IF NOT EXISTS r DOUBLE PRECISION;
UPDATE market_calls SET r = round((
    CASE outcome WHEN 'target' THEN abs(target - entry) WHEN 'stop' THEN -abs(entry - stop)
                 ELSE coalesce(move_pct, 0) / 100 * entry END
    - 1.18 * (0.0005 * entry + CASE outcome WHEN 'target' THEN 0.0002 * target
                               WHEN 'stop' THEN 0.0005 * stop ELSE 0.0005 * entry END)
  )::numeric / abs(entry - stop)::numeric, 3)::float8
 WHERE r IS NULL AND outcome IN ('target', 'stop', 'time') AND entry <> stop;

-- What was learned, one row a day (the screen and Jarvis read the newest)
CREATE TABLE IF NOT EXISTS alert_learning (
    day    DATE PRIMARY KEY,
    ts     TIMESTAMPTZ NOT NULL DEFAULT now(),
    kinds  JSONB NOT NULL,
    note   TEXT NOT NULL DEFAULT ''
);

-- Claude's nightly research ideas that held on the past, tested again on the calls after them:
-- testing -> on (matching calls say WAIT) or dropped; off = the owner turned it off
CREATE TABLE IF NOT EXISTS alert_lessons (
    id         BIGSERIAL PRIMARY KEY,
    title      TEXT NOT NULL,
    why        TEXT NOT NULL DEFAULT '',
    rule       JSONB NOT NULL,
    rule_key   TEXT NOT NULL UNIQUE,
    status     TEXT NOT NULL DEFAULT 'testing' CHECK (status IN ('testing', 'on', 'dropped', 'off')),
    note       TEXT NOT NULL DEFAULT '',
    found_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at TIMESTAMPTZ
);

-- The STRONG alerts' new exits get their own paper record; the old one's trades stay as history.
INSERT INTO strategies (name, state, paused, description) VALUES
  ('conviction_4h', 'paper', coalesce((SELECT paused FROM strategies WHERE name = 'conviction'), FALSE),
   'STRONG alerts as paper trades: entry the alert''s price, stop 1.5 ATR of the 4h chart, no target; '
   'once 1R ahead the stop follows 5 ATR behind the best price. Alerts held back are not traded. '
   'Paper only.')
  ON CONFLICT (name) DO NOTHING;
DELETE FROM strategies WHERE name = 'conviction';

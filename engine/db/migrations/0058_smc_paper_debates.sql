-- Smart money (SMC) signals paper-traded as their own strategies, like the other idea types
-- (engine/agents/setups): measured on live prices before they are ever used for orders. The
-- 2-year backtest found them losing after fees (PLAN.md, Smart money concepts).
INSERT INTO strategies (name, state, paused, description) VALUES
  ('smc_15m', 'paper', FALSE,
   'Smart money 15m: with structure up (down), price dips into an open bullish (bearish) fair '
   'value gap and a bar closes back out of it; entry the close, stop beyond the gap plus 0.2 '
   'ATR, target 2R. Paper only.'),
  ('smc_60m', 'paper', FALSE,
   'Smart money 1h: the same rule on 1h candles. Paper only.')
ON CONFLICT (name) DO NOTHING;

-- Bull vs bear debates asked from the chart (POST /jarvis/debate): the verdict, then the plan
-- replayed on 1m candles to grade it (engine/jarvis/book.py grade_debates). Nothing is traded.
CREATE TABLE IF NOT EXISTS jarvis_debates (
    id          BIGSERIAL PRIMARY KEY,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    task_id     BIGINT UNIQUE REFERENCES jarvis_tasks (id) ON DELETE SET NULL,
    symbol      TEXT NOT NULL,
    side        TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    entry       NUMERIC NOT NULL,
    stop        NUMERIC NOT NULL,
    target      NUMERIC NOT NULL,
    source      TEXT NOT NULL DEFAULT '',
    verdict     TEXT CHECK (verdict IN ('AGREE', 'CAUTION', 'DISAGREE')),
    outcome     TEXT CHECK (outcome IN ('target', 'stop', 'expired')),
    r           NUMERIC,
    graded_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS jarvis_debates_open ON jarvis_debates (ts) WHERE graded_at IS NULL;

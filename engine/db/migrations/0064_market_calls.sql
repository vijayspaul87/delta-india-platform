-- A clear BUY / SELL / WAIT call on every signal alert (engine/analysis/verdict.py), graded
-- afterwards on 1m candles so the cards (and Jarvis) can say how often each kind of call worked.
-- For a WAIT the underlying idea's levels are kept: its outcome says whether waiting was right.
CREATE TABLE IF NOT EXISTS market_calls (
    id          bigserial PRIMARY KEY,
    created_at  timestamptz NOT NULL DEFAULT now(),
    source      text NOT NULL,              -- the alert kind, e.g. signal.confluence
    alert_id    text NOT NULL,              -- the alert's id (one call per alert)
    symbol      text NOT NULL,
    call        text NOT NULL CHECK (call IN ('BUY', 'SELL', 'WAIT')),
    idea_side   text NOT NULL CHECK (idea_side IN ('buy', 'sell')),
    entry       double precision NOT NULL,
    stop        double precision NOT NULL,
    target      double precision NOT NULL,  -- 2R
    agree       int NOT NULL,               -- timeframes with the idea's side
    against     int NOT NULL,               -- timeframes against it
    frames      int NOT NULL,
    confidence  text NOT NULL,
    why         text NOT NULL DEFAULT '',
    title       text NOT NULL DEFAULT '',   -- the alert's title, for the result message
    note        text,                       -- why it passed or failed, in words
    outcome     text CHECK (outcome IN ('target', 'stop', 'time', 'no_data')),
    move_pct    double precision,           -- at the end of the window, in the idea's favour
    graded_at   timestamptz,
    UNIQUE (source, alert_id)
);

CREATE INDEX IF NOT EXISTS market_calls_open ON market_calls (created_at) WHERE outcome IS NULL;
CREATE INDEX IF NOT EXISTS market_calls_source ON market_calls (source, call, created_at DESC);

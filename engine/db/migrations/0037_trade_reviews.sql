-- AI trade reviews: every trade (live, or paper: strategies and autopilot) analysed when it
-- opens and when it closes, plus questions asked about trades (/ask, the journal). The
-- weekly digest turns the reviews into what to change. Read-only analysis; nothing here can
-- place an order.
CREATE TABLE IF NOT EXISTS trade_reviews (
    id          BIGSERIAL PRIMARY KEY,
    trade_key   TEXT,                 -- journal key: live = opening fill id; paper = 'paper:<id>'
    mode        TEXT,                 -- live | paper (NULL for a general question)
    strategy    TEXT,
    symbol      TEXT NOT NULL,
    side        TEXT,
    phase       TEXT NOT NULL CHECK (phase IN ('open', 'close', 'question')),
    question    TEXT,
    grade       TEXT CHECK (grade IN ('A', 'B', 'C', 'D')),
    verdict     TEXT,
    analysis    TEXT NOT NULL,
    improve     TEXT,
    tags        TEXT[] NOT NULL DEFAULT '{}',
    r_mult      NUMERIC,
    model       TEXT,
    created_by  TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS trade_reviews_one_per_phase
    ON trade_reviews (trade_key, phase) WHERE phase IN ('open', 'close');
CREATE INDEX IF NOT EXISTS trade_reviews_key ON trade_reviews (trade_key, created_at);
CREATE INDEX IF NOT EXISTS trade_reviews_recent ON trade_reviews (created_at DESC);

CREATE TABLE IF NOT EXISTS improvement_digests (
    id          BIGSERIAL PRIMARY KEY,
    days        INT NOT NULL,
    trades      INT NOT NULL,
    tally       JSONB NOT NULL,
    changes     JSONB NOT NULL,
    text        TEXT NOT NULL,
    model       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

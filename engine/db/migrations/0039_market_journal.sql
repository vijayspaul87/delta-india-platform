-- Market journal: the AI analyst's check-ins every few minutes per symbol (answers to the same
-- questions, one checkable call) and how each call turned out (graded from the candles).
CREATE TABLE IF NOT EXISTS market_checkins (
    id            BIGSERIAL PRIMARY KEY,
    symbol        TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    price         NUMERIC NOT NULL,
    trend_4h      TEXT,
    headline      TEXT NOT NULL,
    answers       JSONB NOT NULL,                -- {question key: answer}
    bias          TEXT NOT NULL CHECK (bias IN ('up', 'down', 'range')),
    confidence    TEXT NOT NULL CHECK (confidence IN ('low', 'medium', 'high')),
    target        NUMERIC NOT NULL,
    invalid       NUMERIC NOT NULL,
    horizon_min   INT NOT NULL,
    watch         TEXT,
    model         TEXT,
    created_by    TEXT NOT NULL DEFAULT 'reviewer',
    outcome       TEXT CHECK (outcome IN ('hit', 'miss', 'time', 'bad_levels', 'no_data')),
    outcome_at    TIMESTAMPTZ,
    outcome_note  TEXT,
    move_pct      NUMERIC                        -- % move in the call's favour at the window end
);
CREATE INDEX IF NOT EXISTS market_checkins_sym_ts ON market_checkins (symbol, created_at DESC);
CREATE INDEX IF NOT EXISTS market_checkins_open ON market_checkins (created_at)
    WHERE outcome IS NULL;

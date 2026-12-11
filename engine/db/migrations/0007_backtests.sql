-- Backtests started from the Strategies page (run on stored candles, in the background).
CREATE TABLE IF NOT EXISTS backtests (
    id           UUID PRIMARY KEY,
    user_id      BIGINT NOT NULL REFERENCES users (id),
    strategy     TEXT NOT NULL,
    request      JSONB NOT NULL,             -- symbol, days, price source, risk
    params       JSONB NOT NULL,             -- the strategy settings used
    status       TEXT NOT NULL,              -- running | done | failed
    error        TEXT,
    summary      JSONB,                      -- headline stats (for the list)
    result       JSONB,                      -- full report, equity curve, trades
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS backtests_user_idx ON backtests (user_id, created_at DESC);

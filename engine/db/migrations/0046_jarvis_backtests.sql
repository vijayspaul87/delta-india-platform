-- Jarvis's backtest lab (engine/jarvis/lab.py): "backtest everything" by one command or voice.
-- A run tests every strategy that has a backtest (the four bot strategies, the autopilot's
-- setups, FRVP POC retests) on each symbol over Bybit history (years, BYBIT:<symbol>) or
-- Delta's own candles. Queued by Jarvis's backtest_all tool or the Jarvis screen; the jarvis
-- agent runs it in a separate process. Results only: nothing here places orders.
CREATE TABLE IF NOT EXISTS jarvis_backtests (
    id          BIGSERIAL PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by  TEXT NOT NULL,
    source      TEXT NOT NULL CHECK (source IN ('bybit', 'delta')),
    days        INTEGER NOT NULL CHECK (days BETWEEN 7 AND 1095),
    symbols     TEXT[] NOT NULL,
    status      TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'done', 'failed')),
    started_at  TIMESTAMPTZ,
    finished_at TIMESTAMPTZ,
    rows        JSONB,          -- one result per strategy and symbol, best first
    summary     TEXT,           -- plain words, said aloud and posted to Mattermost
    error       TEXT
);

CREATE INDEX IF NOT EXISTS jarvis_backtests_status ON jarvis_backtests (status, id);

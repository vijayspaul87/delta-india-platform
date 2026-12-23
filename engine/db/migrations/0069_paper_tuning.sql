-- The paper tuner (engine/analysis/papertuner.py): every change it made to strategies.paper_params,
-- with the values before and after and the backtest numbers. Never the live settings (params).
CREATE TABLE IF NOT EXISTS paper_tuning_log (
    id          BIGSERIAL PRIMARY KEY,
    strategy    TEXT NOT NULL,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    before      JSONB NOT NULL,             -- paper_params before the change
    after       JSONB NOT NULL,             -- paper_params as the tuner left them
    evidence    JSONB NOT NULL,             -- days, the numbers before, the winner, title, why
    undone      BOOLEAN NOT NULL DEFAULT false,
    undone_at   TIMESTAMPTZ,
    undone_by   TEXT
);
-- at most one change per strategy per (UTC) day, whatever the code does
CREATE UNIQUE INDEX IF NOT EXISTS paper_tuning_log_day
    ON paper_tuning_log (strategy, ((ts AT TIME ZONE 'UTC')::date));
CREATE INDEX IF NOT EXISTS paper_tuning_log_ts ON paper_tuning_log (ts DESC);

-- One row per daily pass, also when nothing changed: a restart does not run it twice.
CREATE TABLE IF NOT EXISTS paper_tuning_runs (
    day     DATE PRIMARY KEY,               -- UTC
    ts      TIMESTAMPTZ NOT NULL DEFAULT now(),
    status  TEXT NOT NULL DEFAULT 'running', -- running / done / failed
    results JSONB NOT NULL DEFAULT '[]'::jsonb  -- per strategy: verdict and note
);

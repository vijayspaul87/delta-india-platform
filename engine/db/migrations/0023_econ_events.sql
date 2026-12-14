-- Economic calendar (US CPI, FOMC, NFP ...) for release alerts (engine/agents/news/calendar.py).
CREATE TABLE IF NOT EXISTS econ_events (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    country     TEXT NOT NULL,
    at          TIMESTAMPTZ NOT NULL,
    impact      TEXT NOT NULL,
    forecast    TEXT NOT NULL DEFAULT '',
    previous    TEXT NOT NULL DEFAULT '',
    alerted     TEXT[] NOT NULL DEFAULT '{}',   -- stages sent: 30m, 5m, now
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS econ_events_at ON econ_events (at);

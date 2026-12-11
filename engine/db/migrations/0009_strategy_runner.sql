-- Strategy runner: per-strategy state (survives restarts) and an event log for the app.
CREATE TABLE IF NOT EXISTS strategy_state (
    name        TEXT PRIMARY KEY REFERENCES strategies (name),
    state       JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS strategy_events (
    id      BIGSERIAL PRIMARY KEY,
    name    TEXT NOT NULL,
    ts      TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind    TEXT NOT NULL,          -- signal | entry | filled | stop | trail | exit | skip | error
    detail  JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS strategy_events_name_idx ON strategy_events (name, ts DESC);

-- Claude models that were gone when a task asked for them, and the model that answered instead
-- (engine/common/modelswitch.py). The owner's settings are never changed by a switch.
CREATE TABLE IF NOT EXISTS model_switches (
    id          BIGSERIAL PRIMARY KEY,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    task        TEXT NOT NULL,              -- checkin, trade_review, jarvis, screen, ...
    from_model  TEXT NOT NULL,              -- the model the setting names
    to_model    TEXT NOT NULL,              -- the one that answered
    reason      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS model_switches_ts ON model_switches (ts DESC);

-- The weekly model check (engine/analysis/modelcheck.py): a report only.
CREATE TABLE IF NOT EXISTS model_checks (
    id      BIGSERIAL PRIMARY KEY,
    ts      TIMESTAMPTZ NOT NULL DEFAULT now(),
    report  JSONB NOT NULL                  -- listed, gone, retiring, newer
);

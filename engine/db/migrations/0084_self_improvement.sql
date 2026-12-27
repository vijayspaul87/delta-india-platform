-- The self-improvement engine (engine/analysis/evolve.py; owner, 2026-12-27), PAPER ONLY and OFF
-- until the owner switches it on. It tries one exit change at a time on the paper bots.

CREATE TABLE IF NOT EXISTS evolve_switch (
    id         INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    enabled    BOOLEAN NOT NULL DEFAULT FALSE,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_by TEXT NOT NULL DEFAULT 'migration',
    ran_day    DATE,                      -- the last daily step
    note       TEXT NOT NULL DEFAULT ''   -- what it did
);
INSERT INTO evolve_switch (id) VALUES (1) ON CONFLICT DO NOTHING;

-- The exits each bot has earned so far (no row: its own). Used only while the switch is on.
CREATE TABLE IF NOT EXISTS evolve_bots (
    strategy   TEXT PRIMARY KEY,
    exits      JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- One change per row: testing -> dropped, or watching -> good / back; undone (by the owner);
-- stopped (the switch went off)
CREATE TABLE IF NOT EXISTS evolve_trials (
    id         BIGSERIAL PRIMARY KEY,
    strategy   TEXT NOT NULL,
    kind       TEXT NOT NULL,             -- trail+, stop-, ...
    before     JSONB NOT NULL,
    after      JSONB NOT NULL,
    status     TEXT NOT NULL DEFAULT 'testing' CHECK (status IN
               ('testing', 'dropped', 'watching', 'good', 'back', 'undone', 'stopped')),
    note       TEXT NOT NULL DEFAULT '',
    result     JSONB,                     -- {n, gain, t}
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    kept_at    TIMESTAMPTZ,
    decided_at TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS evolve_trials_one_at_a_time
    ON evolve_trials (strategy) WHERE status IN ('testing', 'watching');

-- A finished paper trade replayed with other exits: R after fees, worked out once
CREATE TABLE IF NOT EXISTS evolve_replays (
    trade_id BIGINT NOT NULL REFERENCES bot_trades(id) ON DELETE CASCADE,
    exits    TEXT NOT NULL,
    r        DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (trade_id, exits)
);

-- Jarvis's card that asks the owner to switch it on
ALTER TABLE jarvis_proposals DROP CONSTRAINT IF EXISTS jarvis_proposals_kind_check;
ALTER TABLE jarvis_proposals ADD CONSTRAINT jarvis_proposals_kind_check
    CHECK (kind IN ('go_live', 'live_risk', 'resume', 'jarvis_live', 'risk_limits', 'plan_off',
                    'strategy_params', 'alert_trust', 'self_improve'));

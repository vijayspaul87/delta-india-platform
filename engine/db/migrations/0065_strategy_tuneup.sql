-- The weekly tune-up (engine/analysis/tuneup.py): each strategy's settings re-tested on recent
-- candles, one knob at a time; a variant better in both halves of the window is proposed to the
-- owner (a Jarvis card, kind strategy_params), never applied on its own.
CREATE TABLE IF NOT EXISTS strategy_tuneups (
    id          BIGSERIAL PRIMARY KEY,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    strategy    TEXT NOT NULL,
    days        INT NOT NULL,
    base        JSONB NOT NULL,             -- stats of the settings now: all, first / second half
    best        JSONB,                      -- the winning variant: knob, from, to, stats
    tried       JSONB NOT NULL DEFAULT '[]'::jsonb,  -- every variant: knob, value, avg R, halves
    verdict     TEXT NOT NULL,              -- proposed / keep / too_few / no_data
    note        TEXT NOT NULL DEFAULT '',
    proposal_id BIGINT
);
CREATE INDEX IF NOT EXISTS strategy_tuneups_ts ON strategy_tuneups (strategy, ts DESC);

-- Alert kinds whose BUY / SELL calls have not worked lately: their calls become WAIT
-- (engine/analysis/verdict.py). Doubting takes risk away, so it happens on its own (undo on the
-- Jarvis screen); trusting a kind again is a card for the owner.
CREATE TABLE IF NOT EXISTS alert_trust (
    source      TEXT PRIMARY KEY,           -- the alert kind, e.g. signal.reversal
    trusted     BOOLEAN NOT NULL,
    why         TEXT NOT NULL DEFAULT '',
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by  TEXT
);

ALTER TABLE jarvis_proposals DROP CONSTRAINT IF EXISTS jarvis_proposals_kind_check;
ALTER TABLE jarvis_proposals ADD CONSTRAINT jarvis_proposals_kind_check
    CHECK (kind IN ('go_live', 'live_risk', 'resume', 'jarvis_live', 'risk_limits', 'plan_off',
                    'strategy_params', 'alert_trust'));

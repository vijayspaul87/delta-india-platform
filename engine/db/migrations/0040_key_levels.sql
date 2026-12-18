-- Key levels learned from past prices (engine/autopilot/levels.py), rebuilt daily per symbol,
-- and the history replay of each autopilot setup (engine/autopilot/pullback.py) next to its
-- playbook record from real paper trades.
CREATE TABLE IF NOT EXISTS key_levels (
    symbol      TEXT NOT NULL,
    price       NUMERIC NOT NULL,
    lo          NUMERIC NOT NULL,
    hi          NUMERIC NOT NULL,
    touches     INT NOT NULL,           -- swings that formed it
    tests       INT NOT NULL DEFAULT 0, -- later returns to it
    held        INT NOT NULL DEFAULT 0, -- returns that bounced >= 1 ATR
    broke       INT NOT NULL DEFAULT 0, -- returns that closed through it
    hold_rate   NUMERIC,
    strong      BOOLEAN NOT NULL DEFAULT false,
    first_ts    BIGINT NOT NULL,
    last_ts     BIGINT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS key_levels_symbol ON key_levels (symbol, price);

ALTER TABLE autopilot_playbook
    ADD COLUMN IF NOT EXISTS hist_trades   INT,
    ADD COLUMN IF NOT EXISTS hist_avg_r    NUMERIC,
    ADD COLUMN IF NOT EXISTS hist_win_rate NUMERIC,
    ADD COLUMN IF NOT EXISTS hist_pf       NUMERIC,
    ADD COLUMN IF NOT EXISTS hist_days     INT,
    ADD COLUMN IF NOT EXISTS hist_at       TIMESTAMPTZ;

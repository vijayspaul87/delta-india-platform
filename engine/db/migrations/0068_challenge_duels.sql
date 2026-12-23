-- One row per closed trade of yours that was paired with an app call (engine/analysis/challenge.py),
-- so each duel is announced once.
CREATE TABLE IF NOT EXISTS challenge_duels (
    trade_key   TEXT PRIMARY KEY,           -- symbol + open time of your round trip
    symbol      TEXT NOT NULL,
    side        TEXT NOT NULL,
    you_r       DOUBLE PRECISION NOT NULL,
    app_r       DOUBLE PRECISION NOT NULL,
    winner      TEXT NOT NULL,              -- you / app / tie
    call_id     BIGINT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

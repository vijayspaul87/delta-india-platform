-- Every automated entry an entry guard blocked (side cooldown, reversal lock, bounce filter,
-- news blackout, circuit breaker), with the plan it had: later scored against the candles
-- (outcome sl = the guard saved a loss, tp = it missed a winner, none = neither in 3 days).
CREATE TABLE IF NOT EXISTS entry_blocks (
    id           BIGSERIAL PRIMARY KEY,
    ts           TIMESTAMPTZ NOT NULL DEFAULT now(),
    strategy     TEXT NOT NULL,
    mode         TEXT NOT NULL,
    symbol       TEXT NOT NULL,
    side         TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    guard        TEXT NOT NULL,
    reason       TEXT NOT NULL,
    entry        NUMERIC NOT NULL,
    stop_loss    NUMERIC NOT NULL,
    take_profit  NUMERIC NOT NULL,
    outcome      TEXT CHECK (outcome IN ('sl', 'tp', 'none')),
    resolved_at  TIMESTAMPTZ
);
-- one row per signal (a setup can be considered again every cycle)
CREATE UNIQUE INDEX IF NOT EXISTS entry_blocks_one
    ON entry_blocks (strategy, symbol, side, entry, stop_loss);
CREATE INDEX IF NOT EXISTS entry_blocks_open ON entry_blocks (ts) WHERE outcome IS NULL;

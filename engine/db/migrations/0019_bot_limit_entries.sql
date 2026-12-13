-- Smarter bot entries: also take WAIT setups (price still away from the entry) with a resting
-- limit order at the entry that expires after limit_wait_min minutes.
ALTER TABLE bot_config ADD COLUMN IF NOT EXISTS limit_entries BOOLEAN NOT NULL DEFAULT false;
ALTER TABLE bot_config ADD COLUMN IF NOT EXISTS limit_wait_min INT NOT NULL DEFAULT 15
    CHECK (limit_wait_min BETWEEN 1 AND 120);

-- entry_kind: market (READY) or limit (WAIT). A limit trade is pending until filled_at is set;
-- unfilled at expires_at it is cancelled (result 'cancelled', not counted as a trade).
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS entry_kind TEXT NOT NULL DEFAULT 'market'
    CHECK (entry_kind IN ('market', 'limit'));
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS filled_at TIMESTAMPTZ;
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;
UPDATE bot_trades SET filled_at = opened_at WHERE filled_at IS NULL AND result IS DISTINCT FROM 'refused';
ALTER TABLE bot_trades DROP CONSTRAINT IF EXISTS bot_trades_result_check;
ALTER TABLE bot_trades ADD CONSTRAINT bot_trades_result_check
    CHECK (result IN ('tp', 'sl', 'closed', 'refused', 'cancelled'));

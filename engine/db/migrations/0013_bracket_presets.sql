-- Per-symbol stop-loss / take-profit distances in price points (Risk page table). A row
-- overrides the Risk page's stop % and R:R for that symbol in the order ticket, Mattermost
-- setups and TradingView auto-brackets. No row = the % and R:R apply.
CREATE TABLE IF NOT EXISTS bracket_presets (
    symbol         TEXT PRIMARY KEY,
    stop_points    NUMERIC NOT NULL CHECK (stop_points > 0),
    target_points  NUMERIC NOT NULL CHECK (target_points > 0),
    updated_by     TEXT NOT NULL,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

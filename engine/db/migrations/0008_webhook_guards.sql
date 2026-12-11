-- Webhook guard rails against repeated alerts: a position cap and a cooldown between entries.
ALTER TABLE webhooks ADD COLUMN IF NOT EXISTS max_position INTEGER CHECK (max_position > 0);
ALTER TABLE webhooks ADD COLUMN IF NOT EXISTS cooldown_s INTEGER NOT NULL DEFAULT 60
    CHECK (cooldown_s >= 0);
-- existing webhooks: hold at most one order's worth (repeated buys no longer stack up)
UPDATE webhooks SET max_position = max_size WHERE max_position IS NULL;

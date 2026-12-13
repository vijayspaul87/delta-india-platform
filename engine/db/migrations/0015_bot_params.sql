-- Editable strategy settings for the bot / setups (Bot page -> Strategy). Empty = defaults
-- (engine/analysis/entry.py StrategyParams).
ALTER TABLE bot_config ADD COLUMN IF NOT EXISTS params JSONB NOT NULL DEFAULT '{}';

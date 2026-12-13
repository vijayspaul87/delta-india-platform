-- Which strategy a bot trade belongs to: 'pullback' (the bot's own) or a runner strategy
-- (mtf_trend, ob_bands) whose Paper trades are simulated on a live server.
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS strategy TEXT NOT NULL DEFAULT 'pullback';
DROP INDEX IF EXISTS bot_trades_one_open;
CREATE UNIQUE INDEX IF NOT EXISTS bot_trades_one_open_per_strategy
    ON bot_trades (strategy, symbol, mode) WHERE closed_at IS NULL;

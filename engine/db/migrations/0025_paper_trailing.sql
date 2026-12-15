-- Simulated (paper) strategy trades follow the strategy's own exits: a trailing stop and a
-- break-even move, replayed on 1m candles by the bot ledger (engine/agents/setups/bot.py).
-- trail = {"stop0", "atr", "mult", "after_r", "be_r"}; stop_loss shows the current stop.
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS trail JSONB;
ALTER TABLE bot_trades DROP CONSTRAINT IF EXISTS bot_trades_result_check;
ALTER TABLE bot_trades ADD CONSTRAINT bot_trades_result_check
    CHECK (result IN ('tp', 'sl', 'trail', 'closed', 'refused', 'cancelled'));

-- Where each trade was entered (engine/analysis/entrytags.py): against the 4h trend, far from a
-- 30m zone, no room, stop in the noise. Filled in by the setups agent, old trades too.
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS tags JSONB;
CREATE INDEX IF NOT EXISTS bot_trades_untagged_idx ON bot_trades (filled_at)
    WHERE tags IS NULL AND filled_at IS NOT NULL;

-- A strategy without a fixed target stored its entry price as the target, which read as a broken
-- trade. The trades themselves were run correctly (trailing stop, trend change), so their results
-- stay; only the target now says "none" (a price that cannot be reached: far_target in bot.py).
UPDATE bot_trades t SET take_profit = CASE WHEN side = 'buy' THEN entry * 10 ELSE entry / 10 END
  FROM products p
 WHERE p.symbol = t.symbol AND t.runner_managed
   AND t.strategy IN ('mtf_trend', 'ob_bands', 'ob_zones_7m', 'ob_zones_tp')
   AND (abs(t.take_profit - t.entry) < t.entry * 0.000001  -- the entry itself, or "100R away"
        OR (t.risk_usd > 0 AND abs(t.take_profit - t.entry) * t.size * coalesce(p.contract_value, 1)
            >= 90 * t.risk_usd));

-- Blocked signals of those strategies were scored against the same wrong target (a "winner
-- missed" at once): scored again with 2R as the target.
UPDATE entry_blocks SET take_profit = entry + 2 * (entry - stop_loss), outcome = NULL,
       resolved_at = NULL
 WHERE abs(take_profit - entry) < entry * 0.000001 AND stop_loss <> entry;

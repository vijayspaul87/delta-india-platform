-- Trailing stop for manual / bot positions (engine/common/trading/trail.py): per symbol, the
-- first stop (1R), the best price since entry and the last 1m candle looked at.
CREATE TABLE IF NOT EXISTS trail_state (
    symbol      TEXT PRIMARY KEY,
    side        SMALLINT NOT NULL,
    entry       NUMERIC NOT NULL,
    stop0       NUMERIC NOT NULL,
    best        NUMERIC NOT NULL,
    seen        TIMESTAMPTZ NOT NULL,
    asked       NUMERIC,                -- last stop requested (until Delta confirms it)
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- OB zones: entries on 3m candles (owner's choice, 2026-12-15; backtest +1.19R per trade on
-- 180 days of BTC with the trailing stop). Only if still on the 7m default.
UPDATE strategies SET params = params || '{"ltf_minutes": 3}'::jsonb,
       description = replace(description, '7m', '3m')
 WHERE name = 'ob_zones_7m'
   AND (params->>'ltf_minutes' IS NULL OR params->>'ltf_minutes' = '7');

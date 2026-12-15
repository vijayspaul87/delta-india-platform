-- Paper / bot trading on BTC only (TRADE_SYMBOLS, default BTCUSD): strategies set to ETHUSD
-- move to BTCUSD. An open ETH strategy trade is still looked after until it closes.
UPDATE strategies SET params = jsonb_set(params, '{symbol}', '"BTCUSD"')
 WHERE params->>'symbol' = 'ETHUSD';

-- OB zones 7m: trailing stop 10 x the 30m ATR instead of 8 (trail sweep, 180 days of BTC:
-- +1.13R vs +0.82R per trade, last 60 days +0.95R vs +0.06R). Only if still on the old 8.
UPDATE strategies SET params = params || '{"trail_atr": 10}'::jsonb
 WHERE name = 'ob_zones_7m'
   AND (params->>'trail_atr' IS NULL OR (params->>'trail_atr')::float = 8);

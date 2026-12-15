-- Stop to break-even at +2R for the three strategies (owner's go, 2026-12-15): the 10-ATR trail
-- let trades that were +2R come back to a full -1R loss; at 2R the backtest keeps or improves
-- R per trade with more wins and smaller drawdowns (docs/strategies/tuning_2026-12.md).
UPDATE strategies SET params = params || '{"breakeven_r": 2}'::jsonb
 WHERE name IN ('ob_zones_7m', 'mtf_trend', 'ob_bands');

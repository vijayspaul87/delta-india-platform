-- Tuning 2026-12-15 (docs/strategies/tuning_2026-12.md), applied at the owner's request:
-- mtf_trend: 30m entries, trailing stop 10 ATR; ob_bands: trend from the 4h EMA (not the
-- Bayesian indicator), strong rejection close, trailing stop 10 ATR.
UPDATE strategies SET params = params || '{"ltf_minutes": 30, "trail_atr": 10}'::jsonb
 WHERE name = 'mtf_trend';
UPDATE strategies
   SET params = params || '{"trend_source": "htf", "htf_mode": "ema", "strong_close": true, "trail_atr": 10}'::jsonb
 WHERE name = 'ob_bands';

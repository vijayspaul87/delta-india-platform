-- Value-area filter on for the three strategies (owner's go, 2026-12-15): trade only when the
-- entry is inside the last 3 days' value area (docs/strategies/tuning_2026-12.md).
UPDATE strategies SET params = params || '{"value_area_days": 3}'::jsonb
 WHERE name IN ('ob_zones_7m', 'mtf_trend', 'ob_bands');

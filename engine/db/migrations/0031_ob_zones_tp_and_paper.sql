-- OB zones with a fixed 1:4 target (no trailing): a comparison copy of ob_zones_7m (owner's
-- request, 2026-12-15). Backtest, 180 days of BTC: +0.60R per trade vs +2.14R for the trailing
-- version (docs/strategies/tuning_2026-12.md).
INSERT INTO strategies (name, state, paused, description) VALUES
  ('ob_zones_tp', 'backtested', TRUE,
   'OB zones with a fixed take-profit: the same entries as OB zones (30m order-block zones, 3m '
   'rejection candle, 4h EMA trend, value-area filter), but a 1:4 target and no trailing stop. '
   'Comparison copy: backtest +0.60R per trade vs +2.14R for the trailing version. Paper.')
ON CONFLICT (name) DO UPDATE SET description = EXCLUDED.description;

-- Start paper trading on all four strategies and the pullback bot (owner's request). On a live
-- server Paper is simulated (no orders). Anything already trading live is left alone.
UPDATE strategies SET state = 'paper', paused = FALSE
 WHERE name IN ('ob_zones_7m', 'ob_zones_tp', 'mtf_trend', 'ob_bands')
   AND state NOT IN ('live_small', 'live');
UPDATE bot_config SET mode = 'paper' WHERE mode = 'off';

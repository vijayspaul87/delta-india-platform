-- STRONG conviction alerts as real paper trades with their own record (until now they were only
-- graded in market_calls). Paper only.
INSERT INTO strategies (name, state, paused, description) VALUES
  ('conviction', 'paper', FALSE,
   'STRONG alerts (conviction score 5+ of 7) as paper trades: entry the alert''s price, its stop '
   '(1.5 ATR of the 1h chart), target 2R. Alerts Claude holds back are not traded. Paper only.')
ON CONFLICT (name) DO NOTHING;

-- The clear losers stop paper trading (owner, 2026-12-24): after fees they lost on BTC and gold in
-- the 180-day test. Their alerts stay; Bot -> Ideas (or the Strategies page) turns each back on.
UPDATE strategies SET paused = TRUE
 WHERE name IN ('smc_15m', 'frvp_poc', 'missed_retest') AND state = 'paper';

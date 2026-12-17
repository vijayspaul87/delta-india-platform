-- FRVP POC retests traded in PAPER as their own idea type (owner's request, 2026-12-17: "how
-- do we trade at FRVP"): with the 4h trend, price pulls back to the chart's FRVP 1 POC (volume
-- profile of the last big swing) and a 7m candle rejects it; entry the close, stop beyond the
-- POC / candle (0.3-1.5 %), target 2R (engine/analysis/frvp.py). Paper only, like the other
-- idea types: measured before it is ever used for orders.
INSERT INTO strategies (name, state, paused, description) VALUES
  ('frvp_poc', 'paper', FALSE,
   'FRVP POC retest: with the 4h trend, a pullback to the FRVP 1 POC (volume profile of the '
   'last big swing, as on the chart) rejected by a 7m candle; entry the close, stop beyond '
   'the POC (0.3-1.5 %), target 2R. Paper only.')
ON CONFLICT (name) DO NOTHING;

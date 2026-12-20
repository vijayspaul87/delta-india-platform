-- The clubbed strategy (engine/analysis/club.py): of every combination of the platform's own
-- signals tested together on 2 years of BTC candles, the one that held up after fees. A 30m
-- confluence idea is taken only with the 4h trend and after the 4h smart money structure broke
-- against it (a deep pullback). Paper only, beside its parent "confluence".
INSERT INTO strategies (name, state, paused, description) VALUES
  ('club_pullback', 'paper', FALSE,
   'Club: a 30m confluence idea with the 4h trend (close vs EMA 50) after the 4h smart money '
   'structure broke against it: a deep pullback in the trend. Entry the idea''s close, its stop, '
   'target 2R. Paper only.')
ON CONFLICT (name) DO NOTHING;

-- The calm-month STRONG paper bot (engine/analysis/calm.py, docs/strategies/calm_month.md; owner,
-- 2026-12-28): the same STRONG ideas and exits, only while the symbol's month is calmer than usual.

-- was the month calm when the idea came (NULL = not known, or an idea from before the rule)
ALTER TABLE exit_ideas ADD COLUMN IF NOT EXISTS calm BOOLEAN;

INSERT INTO strategies (name, state, paused, description) VALUES
  ('conviction_calm', 'paper', FALSE,
   'STRONG ideas only in a calm month: the last 28 days of hourly prices spread less than usual for '
   'the past year. Same exits as the STRONG alerts: stop 1.5 ATR of the 4h chart, no target, from 1R '
   'ahead the stop follows 5 ATR behind the best price. Promising, not proven. Paper only.')
  ON CONFLICT (name) DO NOTHING;

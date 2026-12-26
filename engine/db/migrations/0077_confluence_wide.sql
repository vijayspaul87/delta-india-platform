-- Confluence with room (engine/analysis/widestop.py): the wide stop found by tuning on bitcoin 2020
-- to 2023 and tested on 2025 to 2026. Paper only, beside its parent "confluence".
INSERT INTO strategies (name, state, paused, description) VALUES
  ('confluence_wide', 'paper', FALSE,
   'Confluence with room: the 30m confluence idea with a stop 4 times as far away (same dollars at '
   'risk, smaller size), no target; once 1R ahead the stop follows 1R behind the best price. '
   'Paper only.')
ON CONFLICT (name) DO NOTHING;

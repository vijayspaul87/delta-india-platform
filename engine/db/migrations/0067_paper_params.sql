-- Paper and live settings apart. `params` stays the live settings; `paper_params` is what a
-- strategy in the 'paper' state trades with. Starts as a copy of today's settings, so nothing
-- changes until the paper tuner writes a new one (engine/analysis/papertuner.py).
ALTER TABLE strategies ADD COLUMN IF NOT EXISTS paper_params JSONB NOT NULL DEFAULT '{}'::jsonb;
UPDATE strategies SET paper_params = params WHERE paper_params = '{}'::jsonb;

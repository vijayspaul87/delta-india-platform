-- When (and by whom) a strategy's paper settings last changed: only paper trades opened after it
-- are proof for them (engine/analysis/papertolive.py).
ALTER TABLE strategies ADD COLUMN IF NOT EXISTS paper_updated_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE strategies ADD COLUMN IF NOT EXISTS paper_updated_by TEXT;

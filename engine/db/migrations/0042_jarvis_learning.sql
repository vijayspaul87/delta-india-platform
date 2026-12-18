-- Jarvis phase 2 (docs/JARVIS.md §5): a pattern carries a check the code can run on later
-- trades; confidence = (agree + 1) / (samples + 2). 0.7+ with 20+ samples -> rule; under 0.3
-- with 10+ samples -> retired.
ALTER TABLE jarvis_memory ADD COLUMN IF NOT EXISTS check_spec JSONB;
ALTER TABLE jarvis_memory ADD COLUMN IF NOT EXISTS samples INT NOT NULL DEFAULT 0;
ALTER TABLE jarvis_memory ADD COLUMN IF NOT EXISTS agree INT NOT NULL DEFAULT 0;
ALTER TABLE jarvis_memory ADD COLUMN IF NOT EXISTS promoted_at TIMESTAMPTZ;
ALTER TABLE jarvis_memory ADD COLUMN IF NOT EXISTS retired_at TIMESTAMPTZ;

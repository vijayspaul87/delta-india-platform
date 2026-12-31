-- The confirmation test keeps STRONG's own stop (owner, 2026-12-31) and goes to the chart and phone:
-- where the paper trade's stop is now, and the price it ended at.
ALTER TABLE confirm_watches ADD COLUMN IF NOT EXISTS stop_now DOUBLE PRECISION;
ALTER TABLE confirm_watches ADD COLUMN IF NOT EXISTS exit DOUBLE PRECISION;

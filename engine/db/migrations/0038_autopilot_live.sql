-- Autopilot books can be LIVE: real orders through Risk -> Execution (engine/agents/autopilot/
-- live.py). Turning a book live needs the owner's step-up and passed readiness checks (API).
ALTER TABLE autopilot_books DROP CONSTRAINT IF EXISTS autopilot_books_mode_check;
ALTER TABLE autopilot_books ADD CONSTRAINT autopilot_books_mode_check
    CHECK (mode IN ('off', 'paper', 'live'));

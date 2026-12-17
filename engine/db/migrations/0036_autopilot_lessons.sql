-- Autopilot: what each closed trade teaches, in one plain sentence (engine/autopilot/policy.py
-- lesson), shown in the journal and the close message (owner, 2026-12-17: "if strategy
-- failure or success should help me").
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS lesson TEXT;

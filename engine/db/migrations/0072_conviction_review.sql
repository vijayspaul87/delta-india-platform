-- Claude's short review of a STRONG conviction alert (engine/analysis/conviction.py): "send: ...",
-- "hold: ..." (kept as paper, not sent) or "not reviewed by Claude (...)". Null for other calls.
ALTER TABLE market_calls ADD COLUMN IF NOT EXISTS review TEXT;

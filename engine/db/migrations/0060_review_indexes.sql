-- Indexes for lookups that scanned whole tables (code review, 2026-12-20).
-- "was this signal alerted already" (setups agent, every bar, per signal)
CREATE INDEX IF NOT EXISTS alert_log_kind_payload_id
    ON alert_log (kind, (payload->>'id'));
-- "was this idea traded already" and the journal / report card by close time
CREATE INDEX IF NOT EXISTS bot_trades_setup_id ON bot_trades (setup_id);
CREATE INDEX IF NOT EXISTS bot_trades_closed_at ON bot_trades (closed_at DESC);

-- What became of the lock-screen P&L per device (engine/agents/alerts/pnlticker.py), shown in
-- Settings > Alerts. Both empty = just chosen: the first one is sent at once.
ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS pnl_sent_at TIMESTAMPTZ;
ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS pnl_error TEXT;

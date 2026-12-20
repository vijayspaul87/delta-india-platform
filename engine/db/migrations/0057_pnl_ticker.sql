-- P&L on the lock screen (engine/agents/alerts/pnlticker.py), chosen per device: off by default
-- (PLAN.md §7: the lock screen shows no amounts unless the owner turns them on for that phone).
ALTER TABLE push_subscriptions ADD COLUMN IF NOT EXISTS pnl_ticker TEXT NOT NULL DEFAULT 'off'
    CHECK (pnl_ticker IN ('off', 'sign', 'amounts'));

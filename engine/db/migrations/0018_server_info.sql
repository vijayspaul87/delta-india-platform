-- Server page: the VPS's renewal date / provider, edited by the owner; renewal reminders
-- (alerts agent) at 30, 14, 7, 3, 1 and 0 days.
CREATE TABLE IF NOT EXISTS server_info (
    id            SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    renewal_date  DATE,
    provider      TEXT NOT NULL DEFAULT '',
    notes         TEXT NOT NULL DEFAULT '',
    updated_by    TEXT NOT NULL DEFAULT 'migration',
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO server_info (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

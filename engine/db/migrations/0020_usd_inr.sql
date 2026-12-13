-- Rupee display: the owner's USD -> INR rate (as Delta shows it on its deposit / withdraw
-- screen; the API has none). Display only: every amount stays in USD; NULL = no rupees shown.
CREATE TABLE IF NOT EXISTS display_settings (
    id          SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    usd_inr     NUMERIC CHECK (usd_inr > 0 AND usd_inr < 1000),
    updated_by  TEXT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO display_settings (id) VALUES (1) ON CONFLICT DO NOTHING;

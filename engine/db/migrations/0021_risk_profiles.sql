-- Size tiers on the Risk page: 500 to 5,000 contracts in steps of 500, each with its own core
-- risk limits (stored only once edited; derived from the size and the BTC price otherwise).
-- Applying one writes its values into risk_limits (scope '*'), which Risk enforces as before;
-- risk_profile_active remembers which.
CREATE TABLE IF NOT EXISTS risk_profiles (
    contracts   INT PRIMARY KEY CHECK (contracts BETWEEN 500 AND 5000 AND contracts % 500 = 0),
    limits      JSONB NOT NULL,
    updated_by  TEXT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS risk_profile_active (
    id          SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    contracts   INT,
    applied_by  TEXT,
    applied_at  TIMESTAMPTZ
);
INSERT INTO risk_profile_active (id) VALUES (1) ON CONFLICT DO NOTHING;

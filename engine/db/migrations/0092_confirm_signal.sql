-- The confirmation test (engine/analysis/confirm.py; owner, 2026-12-31): a second signal beside
-- STRONG that waits for closed 7m candles to agree. Paper only: no alert, bot or order reads this.

CREATE TABLE IF NOT EXISTS confirm_settings (
    id         INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    rsi        DOUBLE PRECISION NOT NULL DEFAULT 60 CHECK (rsi >= 50 AND rsi <= 80),
    candles    INT NOT NULL DEFAULT 30 CHECK (candles BETWEEN 5 AND 200),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_by TEXT NOT NULL DEFAULT 'owner'
);
INSERT INTO confirm_settings (id) VALUES (1) ON CONFLICT DO NOTHING;

-- one row per STRONG signal watched; rsi and candles as they were when it started
CREATE TABLE IF NOT EXISTS confirm_watches (
    id         BIGSERIAL PRIMARY KEY,
    call_id    BIGINT NOT NULL UNIQUE,       -- market_calls.id of the STRONG
    symbol     TEXT NOT NULL,
    side       TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    since      TIMESTAMPTZ NOT NULL,
    price      DOUBLE PRECISION NOT NULL,    -- the signal's price and stop
    stop       DOUBLE PRECISION NOT NULL,
    atr        DOUBLE PRECISION NOT NULL,    -- of the 4h chart, for the trailing exit
    rsi        DOUBLE PRECISION NOT NULL,
    candles    INT NOT NULL,
    seen       INT NOT NULL DEFAULT 0,       -- closed candles looked at
    state      TEXT NOT NULL DEFAULT 'watch' CHECK (state IN ('watch', 'open', 'closed', 'cancelled')),
    decided_at TIMESTAMPTZ,                  -- confirmed or cancelled
    entry      DOUBLE PRECISION,
    new_stop   DOUBLE PRECISION,
    closed_at  TIMESTAMPTZ,
    r          DOUBLE PRECISION,             -- the paper result after fees
    note       TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS confirm_watches_live ON confirm_watches (symbol, since DESC);

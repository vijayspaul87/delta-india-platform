-- Phase 3: order intents, orders, fills, positions, risk limits, kill switch, audit log.

-- Every order action (bot or manual) starts as an intent and must pass Risk before Execution.
CREATE TABLE IF NOT EXISTS order_intents (
    id               UUID PRIMARY KEY,
    idempotency_key  TEXT UNIQUE,              -- caller-supplied; same key = same intent
    client_order_id  TEXT UNIQUE,              -- sent to Delta (32 hex chars) for new orders
    origin           TEXT NOT NULL,            -- manual | <strategy name> | system
    action           TEXT NOT NULL,            -- place | modify | cancel | cancel_all |
                                               -- close_position | close_all | set_leverage
    symbol           TEXT,
    params           JSONB NOT NULL,
    status           TEXT NOT NULL,            -- pending_risk | rejected | approved |
                                               -- submitting | done | failed | unknown
    reject_reason    TEXT,
    risk_checks      JSONB,
    result           JSONB,
    error            TEXT,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS order_intents_status_idx ON order_intents (status, created_at);
CREATE INDEX IF NOT EXISTS order_intents_created_idx ON order_intents (created_at);

-- Orders as known on the exchange (projection of REST responses + private WS updates).
CREATE TABLE IF NOT EXISTS orders (
    id                  BIGINT PRIMARY KEY,         -- Delta order id
    client_order_id     TEXT,
    intent_id           UUID REFERENCES order_intents (id),
    origin              TEXT NOT NULL,              -- manual | <strategy> | external
    symbol              TEXT NOT NULL,
    product_id          BIGINT,
    side                TEXT NOT NULL,
    order_type          TEXT NOT NULL,
    stop_order_type     TEXT,
    size                NUMERIC NOT NULL,
    unfilled_size       NUMERIC,
    limit_price         NUMERIC,
    stop_price          NUMERIC,
    average_fill_price  NUMERIC,
    state               TEXT NOT NULL,              -- open | pending | closed | cancelled
    reduce_only         BOOLEAN,
    post_only           BOOLEAN,
    time_in_force       TEXT,
    bracket_order       BOOLEAN,
    cancellation_reason TEXT,
    raw                 JSONB NOT NULL,
    exch_updated_us     BIGINT NOT NULL DEFAULT 0,  -- Delta updated_at (µs); newer wins
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS orders_state_idx ON orders (state);
CREATE INDEX IF NOT EXISTS orders_coid_idx ON orders (client_order_id);

CREATE TABLE IF NOT EXISTS order_events (
    id        BIGSERIAL PRIMARY KEY,
    ts        TIMESTAMPTZ NOT NULL DEFAULT now(),
    order_id  BIGINT,
    intent_id UUID,
    kind      TEXT NOT NULL,
    payload   JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS order_events_order_idx ON order_events (order_id, ts);

CREATE TABLE IF NOT EXISTS fills (
    fill_id          TEXT PRIMARY KEY,
    order_id         BIGINT,
    client_order_id  TEXT,
    origin           TEXT,
    symbol           TEXT NOT NULL,
    side             TEXT NOT NULL,
    size             NUMERIC NOT NULL,
    price            NUMERIC NOT NULL,
    role             TEXT,
    reason           TEXT,
    position_after   NUMERIC,
    ts               TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS fills_ts_idx ON fills (ts);

CREATE TABLE IF NOT EXISTS positions (
    symbol             TEXT PRIMARY KEY,
    product_id         BIGINT,
    size               NUMERIC NOT NULL,          -- contracts, >0 long, <0 short
    entry_price        NUMERIC,
    liquidation_price  NUMERIC,
    margin             NUMERIC,
    mark_price         NUMERIC,
    unrealized_pnl     NUMERIC,
    realized_pnl       NUMERIC,
    raw                JSONB NOT NULL,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS wallet_snapshots (
    ts               TIMESTAMPTZ NOT NULL DEFAULT now(),
    asset            TEXT NOT NULL,
    balance          NUMERIC,
    available        NUMERIC,
    unrealized_pnl   NUMERIC,                     -- sum over positions settled in this asset
    equity           NUMERIC,
    raw              JSONB NOT NULL,
    PRIMARY KEY (asset, ts)
);

-- Risk limits: scope '*' = global default, or a symbol to override for that symbol.
CREATE TABLE IF NOT EXISTS risk_limits (
    scope       TEXT NOT NULL,
    name        TEXT NOT NULL,
    value       JSONB NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by  TEXT NOT NULL,
    PRIMARY KEY (scope, name)
);

CREATE TABLE IF NOT EXISTS kill_switch (
    id            SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    active        BOOLEAN NOT NULL,
    reason        TEXT,
    changed_by    TEXT NOT NULL,
    changed_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO kill_switch (id, active, changed_by) VALUES (1, FALSE, 'migration')
ON CONFLICT (id) DO NOTHING;

-- Append-only audit log: updates and deletes are refused by trigger.
CREATE TABLE IF NOT EXISTS audit_log (
    id       BIGSERIAL PRIMARY KEY,
    ts       TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor    TEXT NOT NULL,           -- user / device / agent name
    action   TEXT NOT NULL,
    target   TEXT,
    before   JSONB,
    after    JSONB,
    details  JSONB
);
CREATE INDEX IF NOT EXISTS audit_log_ts_idx ON audit_log (ts);

CREATE OR REPLACE FUNCTION audit_log_immutable() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'audit_log is append-only';
END $$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS audit_log_no_update ON audit_log;
CREATE TRIGGER audit_log_no_update BEFORE UPDATE OR DELETE ON audit_log
  FOR EACH ROW EXECUTE FUNCTION audit_log_immutable();
DROP TRIGGER IF EXISTS audit_log_no_truncate ON audit_log;
CREATE TRIGGER audit_log_no_truncate BEFORE TRUNCATE ON audit_log
  FOR EACH STATEMENT EXECUTE FUNCTION audit_log_immutable();

-- Phase 5: inbound webhooks (TradingView alerts -> order intents -> Risk -> Execution).

CREATE TABLE IF NOT EXISTS webhooks (
    id            TEXT PRIMARY KEY,             -- random, public: part of the URL
    user_id       BIGINT NOT NULL REFERENCES users (id),
    name          TEXT NOT NULL UNIQUE,         -- intents get origin 'webhook:<name>'
    source        TEXT NOT NULL DEFAULT 'tradingview',
    secret_hash   TEXT NOT NULL,                -- sha256 of the secret sent in the message
    symbols       TEXT[] NOT NULL,              -- allowlist
    max_size      INTEGER NOT NULL CHECK (max_size > 0),  -- contracts per order
    enabled       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at  TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id           BIGSERIAL PRIMARY KEY,
    webhook_id   TEXT REFERENCES webhooks (id) ON DELETE SET NULL,
    received_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    ip           TEXT,
    accepted     BOOLEAN NOT NULL,
    reason       TEXT,                          -- why it was refused
    intent_id    UUID,
    payload      JSONB                          -- the message with the secret removed
);
CREATE INDEX IF NOT EXISTS webhook_deliveries_hook_idx
    ON webhook_deliveries (webhook_id, received_at DESC);

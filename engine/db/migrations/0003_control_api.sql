-- Phase 4: control API users/auth, idempotency, strategies state, push subscriptions, alerts.

CREATE TABLE IF NOT EXISTS users (
    id           BIGSERIAL PRIMARY KEY,
    username     TEXT NOT NULL UNIQUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    disabled     BOOLEAN NOT NULL DEFAULT FALSE,
    totp_secret  TEXT,                    -- base32; NULL until enrolled
    totp_last_step BIGINT NOT NULL DEFAULT 0  -- last accepted TOTP time step (no replay)
);

CREATE TABLE IF NOT EXISTS webauthn_credentials (
    credential_id  TEXT PRIMARY KEY,      -- base64url
    user_id        BIGINT NOT NULL REFERENCES users (id),
    public_key     BYTEA NOT NULL,
    sign_count     BIGINT NOT NULL DEFAULT 0,
    transports     JSONB,
    name           TEXT,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at   TIMESTAMPTZ
);

-- Pending WebAuthn challenges (single use, short-lived).
CREATE TABLE IF NOT EXISTS auth_challenges (
    id          TEXT PRIMARY KEY,
    user_id     BIGINT,
    purpose     TEXT NOT NULL,            -- register | login | stepup
    challenge   BYTEA NOT NULL,
    expires_at  TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS devices (
    id           BIGSERIAL PRIMARY KEY,
    user_id      BIGINT NOT NULL REFERENCES users (id),
    fingerprint  TEXT NOT NULL,           -- sha256(user agent) + device cookie
    user_agent   TEXT,
    first_ip     TEXT,
    last_ip      TEXT,
    first_seen   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen    TIMESTAMPTZ NOT NULL DEFAULT now(),
    revoked      BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (user_id, fingerprint)
);

CREATE TABLE IF NOT EXISTS sessions (
    id                 TEXT PRIMARY KEY,   -- sha256 of the session token
    refresh_hash       TEXT UNIQUE,        -- sha256 of the current refresh token
    user_id            BIGINT NOT NULL REFERENCES users (id),
    device_id          BIGINT REFERENCES devices (id),
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen          TIMESTAMPTZ NOT NULL DEFAULT now(),
    refresh_expires_at TIMESTAMPTZ NOT NULL,
    stepup_at          TIMESTAMPTZ,
    auth_method        TEXT NOT NULL,      -- totp | passkey
    ip                 TEXT,
    revoked_at         TIMESTAMPTZ,
    old_refresh        TEXT[] NOT NULL DEFAULT '{}'  -- rotated refresh hashes (reuse detection)
);
CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions (user_id);

-- Responses of mutating API calls, keyed by the client's Idempotency-Key.
CREATE TABLE IF NOT EXISTS api_idempotency (
    user_id     BIGINT NOT NULL,
    key         TEXT NOT NULL,
    method      TEXT NOT NULL,
    path        TEXT NOT NULL,
    status      INT NOT NULL,
    body        JSONB NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, key)
);

-- Strategy lifecycle (used from Phase 6): research -> backtested -> paper -> live_small -> live
CREATE TABLE IF NOT EXISTS strategies (
    name        TEXT PRIMARY KEY,
    state       TEXT NOT NULL DEFAULT 'research',
    paused      BOOLEAN NOT NULL DEFAULT TRUE,
    params      JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_by  TEXT
);

CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint    TEXT PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES users (id),
    keys        JSONB NOT NULL,           -- {p256dh, auth}
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_error  TEXT
);

CREATE TABLE IF NOT EXISTS alert_log (
    id        BIGSERIAL PRIMARY KEY,
    ts        TIMESTAMPTZ NOT NULL DEFAULT now(),
    severity  TEXT NOT NULL,              -- info | important | critical
    kind      TEXT NOT NULL,
    title     TEXT NOT NULL,
    body      TEXT,
    channels  JSONB NOT NULL,             -- {"mattermost": "sent", "pushover": "error: ..."}
    payload   JSONB
);
CREATE INDEX IF NOT EXISTS alert_log_ts_idx ON alert_log (ts);

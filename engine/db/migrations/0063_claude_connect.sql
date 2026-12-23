-- Settings -> Claude plan: connect the owner's Claude subscription from the app
-- (api/routes/claudeplan.py asks; the host-side deployer runs the sign-in,
-- engine/scripts/claudeconnect.py). The token itself is never stored here: only in .env.
-- `code` is the one-time sign-in code, cleared as soon as the deployer uses it.
CREATE TABLE IF NOT EXISTS claude_connect (
    id           bigserial PRIMARY KEY,
    status       text NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'starting', 'link', 'code', 'saving', 'done',
                                   'failed', 'cancelled')),
    url          text,
    code         text,
    message      text,
    requested_by text NOT NULL,
    requested_at timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz
);

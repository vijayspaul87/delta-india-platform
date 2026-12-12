-- Deploy button (docs/SERVER_RUNBOOK.md, "Deploying from the app"). The API only reads
-- deploy_state and inserts deploy_requests; the host-side deployer (engine/scripts/deployer.py,
-- a systemd timer as the tradearena user) does git + docker. The API never gets Docker or git.
CREATE TABLE IF NOT EXISTS deploy_state (
    id           SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    head         TEXT NOT NULL,            -- commit the server runs
    origin_main  TEXT NOT NULL,            -- origin/main at the last fetch
    pending      JSONB NOT NULL DEFAULT '[]',  -- commits on origin/main not deployed, newest first
    recent       JSONB NOT NULL DEFAULT '[]',  -- deployed history (HEAD first): roll-back targets
    require_ci   BOOLEAN NOT NULL DEFAULT false,
    fetch_error  TEXT,
    checked_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS deploy_requests (
    id            BIGSERIAL PRIMARY KEY,
    kind          TEXT NOT NULL CHECK (kind IN ('deploy', 'rollback')),
    target        TEXT NOT NULL,
    when_flat     BOOLEAN NOT NULL DEFAULT false,
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN
                  ('pending', 'waiting_flat', 'running', 'done', 'failed', 'rolled_back',
                   'cancelled')),
    requested_by  TEXT NOT NULL,
    requested_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    previous      TEXT,
    started_at    TIMESTAMPTZ,
    finished_at   TIMESTAMPTZ,
    message       TEXT,
    log           TEXT NOT NULL DEFAULT ''
);
-- at most one open request at a time
CREATE UNIQUE INDEX IF NOT EXISTS deploy_requests_one_open ON deploy_requests ((true))
    WHERE status IN ('pending', 'waiting_flat', 'running');

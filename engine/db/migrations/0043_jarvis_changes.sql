-- Jarvis phase 3 (docs/JARVIS.md §3, §7): changes it makes on its own can be undone, things
-- only the owner may do become proposals (approve with step-up), and ideas for what to build
-- next are kept as a list for the next Claude Code session.

-- Every change Jarvis makes (pause a book, paper risk / caps, hold a setup off), with the
-- values before and after, so the owner can undo it with one tap.
CREATE TABLE IF NOT EXISTS jarvis_changes (
    id         BIGSERIAL PRIMARY KEY,
    ts         TIMESTAMPTZ NOT NULL DEFAULT now(),
    task_id    BIGINT REFERENCES jarvis_tasks (id) ON DELETE SET NULL,
    tool       TEXT NOT NULL,
    symbol     TEXT,
    summary    TEXT NOT NULL,
    before     JSONB NOT NULL,
    after      JSONB NOT NULL,
    undone_at  TIMESTAMPTZ,
    undone_by  TEXT
);
CREATE INDEX IF NOT EXISTS jarvis_changes_ts ON jarvis_changes (ts DESC);

-- What only the owner may do (go live, more risk on a live book, resume a paused live book):
-- Jarvis proposes, the owner approves (step-up where it adds risk) or rejects. Expires.
CREATE TABLE IF NOT EXISTS jarvis_proposals (
    id          BIGSERIAL PRIMARY KEY,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    task_id     BIGINT REFERENCES jarvis_tasks (id) ON DELETE SET NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('go_live', 'live_risk', 'resume')),
    symbol      TEXT NOT NULL,
    args        JSONB NOT NULL DEFAULT '{}'::jsonb,
    title       TEXT NOT NULL,
    why         TEXT NOT NULL,
    evidence    TEXT,
    status      TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'approved', 'rejected', 'expired', 'failed')),
    expires_at  TIMESTAMPTZ NOT NULL DEFAULT now() + interval '24 hours',
    decided_by  TEXT,
    decided_at  TIMESTAMPTZ,
    result      TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS jarvis_proposals_one_pending
    ON jarvis_proposals (kind, symbol) WHERE status = 'pending';

-- "Build next": improvements Jarvis would make to the platform, for a Claude Code session.
CREATE TABLE IF NOT EXISTS jarvis_ideas (
    id          BIGSERIAL PRIMARY KEY,
    ts          TIMESTAMPTZ NOT NULL DEFAULT now(),
    task_id     BIGINT REFERENCES jarvis_tasks (id) ON DELETE SET NULL,
    title       TEXT NOT NULL,
    why         TEXT NOT NULL,
    evidence    TEXT,
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'done', 'dismissed')),
    decided_by  TEXT,
    decided_at  TIMESTAMPTZ
);

-- A setup held off on one book by Jarvis (or the owner) until a time; the nightly review's
-- playbook state is kept as it is, the hold sits on top.
ALTER TABLE autopilot_playbook ADD COLUMN IF NOT EXISTS hold_until TIMESTAMPTZ;
ALTER TABLE autopilot_playbook ADD COLUMN IF NOT EXISTS hold_reason TEXT;

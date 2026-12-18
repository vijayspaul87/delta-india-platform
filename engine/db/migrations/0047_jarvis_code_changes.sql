-- Jarvis deploy flow (engine/jarvis/codeflow.py, docs/JARVIS.md §11): a code change asked of
-- Jarvis (or typed by the owner) goes owner approval -> GitHub issue for Claude Code (the
-- claude.yml workflow writes it on a claude/ branch) -> pull request -> CI -> owner's "Merge
-- & deploy" (step-up) -> the host deployer. Jarvis only drafts: sending, merging and
-- deploying are the owner's, and the GitHub token lives only in the API container.
CREATE TABLE IF NOT EXISTS jarvis_code_changes (
    id            BIGSERIAL PRIMARY KEY,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by    TEXT NOT NULL,          -- agent:jarvis or user:<name>
    task_id       BIGINT,                 -- the Jarvis task that drafted it
    idea_id       BIGINT,                 -- from the build list (jarvis_ideas)
    title         TEXT NOT NULL,
    request       TEXT NOT NULL,          -- what to change and why
    acceptance    TEXT,                   -- how to tell it is done
    status        TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN (
                    'proposed', 'sent', 'pr', 'ready', 'ci_failed', 'merged', 'deploying',
                    'deployed', 'deploy_failed', 'rejected', 'cancelled', 'failed')),
    sent_by       TEXT,
    sent_at       TIMESTAMPTZ,
    issue_number  INTEGER,
    branch        TEXT,
    pr_number     INTEGER,
    head_sha      TEXT,
    ci            TEXT,                   -- pending | success | failure
    files         JSONB,                  -- [{file, additions, deletions}] of the PR
    merged_by     TEXT,
    merge_sha     TEXT,
    when_flat     BOOLEAN NOT NULL DEFAULT false,
    deploy_id     BIGINT,                 -- deploy_requests.id
    message       TEXT                    -- the latest news, in plain words
);

CREATE INDEX IF NOT EXISTS jarvis_code_changes_status ON jarvis_code_changes (status, id);

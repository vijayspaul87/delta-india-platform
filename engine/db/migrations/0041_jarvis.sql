-- Jarvis, the operator agent (docs/JARVIS.md, PLAN.md §4.13).
-- A task is one "thought": a trigger (an event, the owner's question, a schedule) worked on in
-- rounds of Claude + tools. Every round is saved (messages), so a restart resumes it.
CREATE TABLE IF NOT EXISTS jarvis_tasks (
    id            BIGSERIAL PRIMARY KEY,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    origin        TEXT NOT NULL CHECK (origin IN ('owner', 'event', 'schedule')),
    trigger_kind  TEXT NOT NULL,
    title         TEXT NOT NULL,
    prompt        TEXT NOT NULL,
    model         TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'queued'
                  CHECK (status IN ('queued', 'running', 'done', 'failed', 'cancelled')),
    rounds        INT NOT NULL DEFAULT 0,
    attempts      INT NOT NULL DEFAULT 0,
    cost_usd      NUMERIC NOT NULL DEFAULT 0,
    input_tokens  BIGINT NOT NULL DEFAULT 0,
    output_tokens BIGINT NOT NULL DEFAULT 0,
    messages      JSONB NOT NULL DEFAULT '[]',
    steer         TEXT,             -- the owner's note, delivered at the start of the next round
    finish        BOOLEAN NOT NULL DEFAULT false,  -- "write it up now": next round, no tools
    answer        TEXT,
    error         TEXT,
    created_by    TEXT NOT NULL DEFAULT 'jarvis',
    started_at    TIMESTAMPTZ,
    finished_at   TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS jarvis_tasks_status_idx ON jarvis_tasks (status, id);
CREATE INDEX IF NOT EXISTS jarvis_tasks_created_idx ON jarvis_tasks (created_at DESC);

-- What happened behind the scenes, step by step (the Jarvis page's live feed).
CREATE TABLE IF NOT EXISTS jarvis_steps (
    id        BIGSERIAL PRIMARY KEY,
    task_id   BIGINT REFERENCES jarvis_tasks (id) ON DELETE CASCADE,
    ts        TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind      TEXT NOT NULL
              CHECK (kind IN ('trigger', 'think', 'tool', 'act', 'answer', 'learn', 'error', 'skip')),
    title     TEXT NOT NULL,
    detail    JSONB,
    cost_usd  NUMERIC NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS jarvis_steps_task_idx ON jarvis_steps (task_id, id);
CREATE INDEX IF NOT EXISTS jarvis_steps_ts_idx ON jarvis_steps (ts DESC);

-- What it learned. Confidence moves with later results (phase 2); kinds per docs/JARVIS.md §5.
CREATE TABLE IF NOT EXISTS jarvis_memory (
    id            BIGSERIAL PRIMARY KEY,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind          TEXT NOT NULL CHECK (kind IN ('fact', 'pattern', 'rule', 'mistake', 'note')),
    symbol        TEXT,
    text          TEXT NOT NULL,
    evidence      TEXT,
    confidence    NUMERIC NOT NULL DEFAULT 0.5 CHECK (confidence BETWEEN 0 AND 1),
    uses          INT NOT NULL DEFAULT 0,
    retired       BOOLEAN NOT NULL DEFAULT false,
    task_id       BIGINT REFERENCES jarvis_tasks (id) ON DELETE SET NULL,
    last_checked  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS jarvis_memory_kind_idx ON jarvis_memory (kind, confidence DESC)
    WHERE NOT retired;

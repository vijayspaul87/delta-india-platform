-- Claude's idea desk (engine/analysis/ideadesk.py): new strategies written as rules, tested on past
-- prices, the ones that pass paper traded with their own record. Paper only.
CREATE TABLE IF NOT EXISTS desk_runs (
    id          BIGSERIAL PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by  TEXT NOT NULL,
    night       TEXT UNIQUE,               -- the nightly session of this date; NULL = asked for
    status      TEXT NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'running', 'done', 'failed')),
    note        TEXT NOT NULL DEFAULT '',
    finished_at TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS desk_ideas (
    id          BIGSERIAL PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_by  TEXT NOT NULL,
    run_id      BIGINT REFERENCES desk_runs (id),
    symbol      TEXT NOT NULL,
    title       TEXT NOT NULL,
    why         TEXT NOT NULL,
    spec        JSONB NOT NULL,            -- engine/strategies/rules.py
    key         TEXT NOT NULL UNIQUE,      -- the same rules are never tested twice
    status      TEXT NOT NULL
                CHECK (status IN ('failed', 'few', 'waiting', 'paper', 'proven', 'retired')),
    test        JSONB NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    paper_since TIMESTAMPTZ,
    decided_at  TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS desk_ideas_status_idx ON desk_ideas (status);

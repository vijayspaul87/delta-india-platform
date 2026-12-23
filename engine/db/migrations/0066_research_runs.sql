-- The nightly research session (engine/analysis/research.py): Claude's ideas on the spare plan
-- usage, each tested by code on the graded alert calls and closed trades (older / newer half).
-- One row per night; ideas holds every idea with its filter and test result.
CREATE TABLE IF NOT EXISTS research_runs (
    id      BIGSERIAL PRIMARY KEY,
    ts      TIMESTAMPTZ NOT NULL DEFAULT now(),
    night   TEXT NOT NULL UNIQUE,              -- YYYY-MM-DD of the evening it started
    status  TEXT NOT NULL,                     -- done / too_few
    ideas   JSONB NOT NULL DEFAULT '[]'::jsonb,
    note    TEXT NOT NULL DEFAULT ''
);

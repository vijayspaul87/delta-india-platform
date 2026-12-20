-- Jarvis's free brain (engine/jarvis/brain.py, docs/JARVIS.md §8b).
-- How the owner asked: 'voice' or 'text' (both are learned from).
ALTER TABLE jarvis_tasks ADD COLUMN IF NOT EXISTS via TEXT;

-- Learned answers: a wording the AI answered 2+ times with the same read tools. Next time those
-- tools run and their text is the answer, without the AI. Trained every night by code.
CREATE TABLE IF NOT EXISTS jarvis_learned (
    id           BIGSERIAL PRIMARY KEY,
    key          TEXT NOT NULL UNIQUE,            -- the question's words, sorted (English)
    calls        JSONB NOT NULL,                  -- [{"tool", "args", "symbol"}], read tools only
    examples     TEXT[] NOT NULL DEFAULT '{}',    -- the owner's own wordings (latest last)
    seen         INT NOT NULL DEFAULT 0,          -- times asked (last 60 days)
    agree        INT NOT NULL DEFAULT 0,          -- of those, answered with these tools
    voice        INT NOT NULL DEFAULT 0,          -- of those, spoken
    enabled      BOOLEAN NOT NULL DEFAULT true,   -- the owner can switch one off; it stays off
    uses         INT NOT NULL DEFAULT 0,          -- times answered free
    learned_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    trained_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_used_at TIMESTAMPTZ
);

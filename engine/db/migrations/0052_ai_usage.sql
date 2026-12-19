-- Every AI call outside Jarvis's own tasks (market check-ins, trade reviews, trade questions,
-- the weekly digest, the analyst): what it was for, the model and what it cost. Jarvis's tasks
-- keep their cost in jarvis_tasks; `server.sh jarvis-spend` adds both up.
CREATE TABLE IF NOT EXISTS ai_usage (
    id            BIGSERIAL PRIMARY KEY,
    ts            TIMESTAMPTZ NOT NULL DEFAULT now(),
    purpose       TEXT NOT NULL,
    model         TEXT NOT NULL,
    input_tokens  INT NOT NULL DEFAULT 0,
    output_tokens INT NOT NULL DEFAULT 0,
    cost_usd      NUMERIC NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ai_usage_ts ON ai_usage (ts DESC);

-- Jarvis trading, stages 2 and 3 (docs/JARVIS.md §8).
-- Its book's switch: off / paper / live. Paper is the default; live only by the owner (a
-- proposal approved with step-up, or the switch on the Jarvis screen), and only while its paper
-- record passes the readiness checks. Live trades are order intents (origin 'jarvis') that go
-- Risk -> Execution like every other order; small caps of their own.
CREATE TABLE IF NOT EXISTS jarvis_book (
    id              INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    mode            TEXT NOT NULL DEFAULT 'paper' CHECK (mode IN ('off', 'paper', 'live')),
    live_risk_usd   NUMERIC NOT NULL DEFAULT 2 CHECK (live_risk_usd > 0 AND live_risk_usd <= 50),
    live_max_day    INT NOT NULL DEFAULT 2 CHECK (live_max_day >= 0 AND live_max_day <= 10),
    demoted_at      TIMESTAMPTZ,
    demote_reason   TEXT,
    updated_by      TEXT,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO jarvis_book (id) VALUES (1) ON CONFLICT DO NOTHING;

-- Stage 2: Jarvis says "I'm ready" with a proposal the owner approves (step-up) or rejects.
ALTER TABLE jarvis_proposals DROP CONSTRAINT IF EXISTS jarvis_proposals_kind_check;
ALTER TABLE jarvis_proposals ADD CONSTRAINT jarvis_proposals_kind_check
    CHECK (kind IN ('go_live', 'live_risk', 'resume', 'jarvis_live'));

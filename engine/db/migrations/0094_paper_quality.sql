-- Quality trades only on paper (engine/analysis/paperquality.py; owner, 2027-01-02): only the
-- strategies that earned on old and new prices open paper trades. ON, as asked. Live reads nothing here.

CREATE TABLE IF NOT EXISTS paper_quality (
    id         INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    on_        BOOLEAN NOT NULL DEFAULT TRUE,
    changed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_by TEXT NOT NULL DEFAULT 'owner'
);
INSERT INTO paper_quality (id) VALUES (1) ON CONFLICT DO NOTHING;

-- Jarvis's card that asks the owner to let every paper bot trade again
ALTER TABLE jarvis_proposals DROP CONSTRAINT IF EXISTS jarvis_proposals_kind_check;
ALTER TABLE jarvis_proposals ADD CONSTRAINT jarvis_proposals_kind_check
    CHECK (kind IN ('go_live', 'live_risk', 'resume', 'jarvis_live', 'risk_limits', 'plan_off',
                    'strategy_params', 'alert_trust', 'self_improve', 'all_alerts', 'paper_all'));

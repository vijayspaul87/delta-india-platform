-- STRONG only alerts (engine/common/alertroute.py; owner, 2026-12-31): the phone and Mattermost
-- get only the STRONG buys and sells; the other trade ideas stay in the app. ON, as asked.

CREATE TABLE IF NOT EXISTS alert_route (
    id          INT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    strong_only BOOLEAN NOT NULL DEFAULT TRUE,
    changed_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    changed_by  TEXT NOT NULL DEFAULT 'owner'
);
INSERT INTO alert_route (id) VALUES (1) ON CONFLICT DO NOTHING;

-- Jarvis's card that asks the owner to send every idea again
ALTER TABLE jarvis_proposals DROP CONSTRAINT IF EXISTS jarvis_proposals_kind_check;
ALTER TABLE jarvis_proposals ADD CONSTRAINT jarvis_proposals_kind_check
    CHECK (kind IN ('go_live', 'live_risk', 'resume', 'jarvis_live', 'risk_limits', 'plan_off',
                    'strategy_params', 'alert_trust', 'self_improve', 'all_alerts'));

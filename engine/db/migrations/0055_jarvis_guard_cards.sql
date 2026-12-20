-- Jarvis proposal cards for the owner's own guards: risk_limits (a looser guard value: losing
-- hours, edge guard, trail / part profit for every trade) and plan_off (trail stop or part
-- profit off for one position). The owner approves (step-up when it loosens) or rejects.
ALTER TABLE jarvis_proposals DROP CONSTRAINT IF EXISTS jarvis_proposals_kind_check;
ALTER TABLE jarvis_proposals ADD CONSTRAINT jarvis_proposals_kind_check
    CHECK (kind IN ('go_live', 'live_risk', 'resume', 'jarvis_live', 'risk_limits', 'plan_off'));

-- Edge-fading guard (engine/common/trading/edge.py): the last time each bot / strategy was
-- found doing clearly worse than its own record, so it is told (or paused) once, not daily.
CREATE TABLE IF NOT EXISTS edge_checks (
    strategy    TEXT PRIMARY KEY,
    flagged_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    recent_r    NUMERIC NOT NULL,
    base_r      NUMERIC NOT NULL,
    action      TEXT NOT NULL CHECK (action IN ('alert', 'pause', 'alert_only'))
);

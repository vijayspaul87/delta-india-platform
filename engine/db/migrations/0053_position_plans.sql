-- What you chose for your own live position (owner, 2026-12-20): trail its stop-loss, and take
-- part of the profit early. One row per symbol (Delta keeps one position per symbol), for one
-- side. trail / partial NULL = follow the Risk page switches (my_trail_all / my_partial_all);
-- true / false = the box you ticked on the order or the position. seen_open: a resting limit
-- order keeps its plan until it fills; the plan ends when that position closes or flips.
-- Engine: engine/common/trading/trail.py.
CREATE TABLE IF NOT EXISTS position_plans (
    symbol        TEXT PRIMARY KEY,
    side          SMALLINT NOT NULL CHECK (side IN (-1, 1)),
    trail         BOOLEAN,
    partial       BOOLEAN,
    partial_done  BOOLEAN NOT NULL DEFAULT false,
    set_by        TEXT NOT NULL,
    set_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    seen_open     BOOLEAN NOT NULL DEFAULT false
);

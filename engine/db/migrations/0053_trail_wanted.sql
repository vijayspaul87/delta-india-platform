-- Trailing stop by choice (owner, 2026-12-20): your own live positions trail only when you ask
-- for it, with the "Trail stop" box on the order or the switch on the position. One row per
-- symbol (Delta keeps one position per symbol): the side it is for, who asked, and whether that
-- position has been seen open (so a resting limit order keeps its wish until it fills, and the
-- wish ends when the position closes or flips). Engine: engine/common/trading/trail.py.
CREATE TABLE IF NOT EXISTS trail_wanted (
    symbol     TEXT PRIMARY KEY,
    side       SMALLINT NOT NULL CHECK (side IN (-1, 1)),
    set_by     TEXT NOT NULL,
    set_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    seen_open  BOOLEAN NOT NULL DEFAULT false
);

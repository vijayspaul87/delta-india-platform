-- Each idea alert replayed a second way (owner, 2026-12-27: "in profit, then it turns back and hits
-- the stop"): the stop 4x as far away, a quarter of the size, trailing 1R behind the best price from
-- +1R, as the paper bot Confluence with room trades it (engine/analysis/widestop.py). Its R is of
-- the wider stop, so 1R is the same dollars both ways. Display and learning only.
ALTER TABLE idea_results
    ADD COLUMN IF NOT EXISTS room_outcome TEXT
        CHECK (room_outcome IN ('stop', 'trail', 'time', 'open', 'no_data')),
    ADD COLUMN IF NOT EXISTS room_r   DOUBLE PRECISION,  -- after fees
    ADD COLUMN IF NOT EXISTS room_usd NUMERIC;           -- after fees, at a quarter of shown_lots

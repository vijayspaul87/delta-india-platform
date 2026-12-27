-- What each idea alert would have made (engine/analysis/ideareplay.py; owner, 2026-12-27): its
-- entry, stop and 2R target replayed on 1m candles, fees in, at the size paper trades are shown
-- at. One row per alert; an 'open' one is replayed again until its window is over. Display and
-- learning only: nothing here is a trade.
CREATE TABLE IF NOT EXISTS idea_results (
    alert_id   BIGINT PRIMARY KEY REFERENCES alert_log (id) ON DELETE CASCADE,
    outcome    TEXT NOT NULL CHECK (outcome IN ('target', 'stop', 'time', 'open', 'no_data')),
    exit_price NUMERIC,
    exit_at    TIMESTAMPTZ,
    r          DOUBLE PRECISION,    -- after fees
    best_r     DOUBLE PRECISION,    -- the furthest it went the idea's way, before fees
    pnl_usd    NUMERIC,             -- after fees, at shown_lots
    checked_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- the size a paper result is shown at (the same rule as the bot_trades_shown view, 0080)
CREATE OR REPLACE FUNCTION shown_lots(sym TEXT, cv NUMERIC) RETURNS INT LANGUAGE sql IMMUTABLE AS $$
    SELECT CASE sym WHEN 'BTCUSD' THEN 1000 WHEN 'XAUTUSD' THEN 10000
           ELSE greatest(1, round(1 / coalesce(nullif(cv, 0), 1)))::int END
$$;

-- Trade journal: the owner's notes on a trade. A trade is identified by the id of the fill
-- that opened it (trades themselves are derived from fills, not stored).
CREATE TABLE IF NOT EXISTS journal_notes (
    trade_key   TEXT PRIMARY KEY,
    note        TEXT NOT NULL DEFAULT '',
    tags        TEXT[] NOT NULL DEFAULT '{}',
    rating      SMALLINT CHECK (rating BETWEEN 1 AND 5),
    updated_by  TEXT NOT NULL,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

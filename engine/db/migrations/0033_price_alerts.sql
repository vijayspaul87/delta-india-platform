-- Price alerts (full-screen chart): notify (Mattermost, push, ntfy) when the mark price crosses
-- a level. Checked by the alerts agent every few seconds against mark_prices; one-shot: a
-- crossed alert is switched off with when / at what price it fired.
CREATE TABLE IF NOT EXISTS price_alerts (
    id               BIGSERIAL PRIMARY KEY,
    symbol           TEXT NOT NULL,
    price            NUMERIC NOT NULL CHECK (price > 0),
    note             TEXT NOT NULL DEFAULT '',
    created_by       TEXT NOT NULL,
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    active           BOOLEAN NOT NULL DEFAULT true,
    last_price       NUMERIC,                -- the mark at the previous check (crossing test)
    triggered_at     TIMESTAMPTZ,
    triggered_price  NUMERIC
);
CREATE INDEX IF NOT EXISTS price_alerts_active_idx ON price_alerts (active, symbol);

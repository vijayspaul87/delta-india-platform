-- Order book walls (engine/analysis/bigflow.py): big resting orders found in the market data
-- agent's full local book every 30 s, within 1.5% of the price. Small: a few rows per record.
CREATE TABLE IF NOT EXISTS book_walls (
    ts      TIMESTAMPTZ NOT NULL,
    symbol  TEXT NOT NULL,
    side    TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    price   NUMERIC NOT NULL,
    bucket  NUMERIC NOT NULL,
    size    NUMERIC NOT NULL,
    mult    REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS book_walls_symbol_ts ON book_walls (symbol, ts DESC);

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'timescaledb') THEN
    PERFORM create_hypertable('book_walls', 'ts', chunk_time_interval => INTERVAL '7 days',
                              if_not_exists => TRUE, migrate_data => TRUE);
    PERFORM add_retention_policy('book_walls', INTERVAL '30 days', if_not_exists => TRUE);
  END IF;
END $$;

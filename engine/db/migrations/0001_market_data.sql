-- Phase 2: market data storage.
-- Works on plain Postgres 16; Timescale features (hypertables, compression, retention) are
-- applied only when the timescaledb extension is available (it is in infra/docker-compose).

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_available_extensions WHERE name = 'timescaledb') THEN
    CREATE EXTENSION IF NOT EXISTS timescaledb;
  END IF;
END $$;

CREATE TABLE IF NOT EXISTS products (
    id              BIGINT PRIMARY KEY,
    symbol          TEXT NOT NULL UNIQUE,
    contract_type   TEXT,
    state           TEXT,
    trading_status  TEXT,
    tick_size       NUMERIC,
    contract_value  NUMERIC,
    raw             JSONB NOT NULL,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- OHLC candles. source: 'ws' (live feed) or 'rest' (/v2/history/candles, authoritative).
CREATE TABLE IF NOT EXISTS candles (
    symbol      TEXT NOT NULL,
    resolution  TEXT NOT NULL,
    is_mark     BOOLEAN NOT NULL DEFAULT FALSE,
    ts          TIMESTAMPTZ NOT NULL,           -- candle start
    open        NUMERIC NOT NULL,
    high        NUMERIC NOT NULL,
    low         NUMERIC NOT NULL,
    close       NUMERIC NOT NULL,
    volume      NUMERIC,
    source      TEXT NOT NULL,
    closed      BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, resolution, is_mark, ts)
);

-- Public trades ("ticks"). Delta sends no trade id; the composite key dedupes replays.
CREATE TABLE IF NOT EXISTS ticks (
    ts          TIMESTAMPTZ NOT NULL,
    symbol      TEXT NOT NULL,
    price       NUMERIC NOT NULL,
    size        NUMERIC NOT NULL,
    buyer_role  TEXT NOT NULL,
    PRIMARY KEY (symbol, ts, price, size, buyer_role)
);

CREATE TABLE IF NOT EXISTS orderbook_snapshots (
    ts      TIMESTAMPTZ NOT NULL,
    symbol  TEXT NOT NULL,
    seq     BIGINT NOT NULL,
    bids    JSONB NOT NULL,   -- [[price, size], ...] best first
    asks    JSONB NOT NULL,
    PRIMARY KEY (symbol, ts)
);

CREATE TABLE IF NOT EXISTS mark_prices (
    ts      TIMESTAMPTZ NOT NULL,
    symbol  TEXT NOT NULL,
    price   NUMERIC NOT NULL,
    PRIMARY KEY (symbol, ts)
);

CREATE TABLE IF NOT EXISTS funding_rates (
    ts               TIMESTAMPTZ NOT NULL,
    symbol           TEXT NOT NULL,
    rate             NUMERIC NOT NULL,
    interval_s       INTEGER,
    next_funding_at  TIMESTAMPTZ,
    PRIMARY KEY (symbol, ts)
);

-- Periods where a feed was down or out of sync. gap_end NULL = still open.
CREATE TABLE IF NOT EXISTS data_gaps (
    id           BIGSERIAL PRIMARY KEY,
    feed         TEXT NOT NULL,           -- ws_public | ws_private | book:<symbol> | ...
    symbol       TEXT,
    gap_start    TIMESTAMPTZ NOT NULL,
    gap_end      TIMESTAMPTZ,
    reason       TEXT NOT NULL,
    backfilled   BOOLEAN NOT NULL DEFAULT FALSE,
    detected_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS data_gaps_start_idx ON data_gaps (gap_start);

CREATE TABLE IF NOT EXISTS system_events (
    id       BIGSERIAL PRIMARY KEY,
    ts       TIMESTAMPTZ NOT NULL DEFAULT now(),
    kind     TEXT NOT NULL,
    payload  JSONB NOT NULL
);

DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'timescaledb') THEN
    PERFORM create_hypertable('ticks', 'ts', chunk_time_interval => INTERVAL '1 day',
                              if_not_exists => TRUE);
    PERFORM create_hypertable('orderbook_snapshots', 'ts',
                              chunk_time_interval => INTERVAL '1 day', if_not_exists => TRUE);
    PERFORM create_hypertable('mark_prices', 'ts', chunk_time_interval => INTERVAL '1 day',
                              if_not_exists => TRUE);
    PERFORM create_hypertable('candles', 'ts', chunk_time_interval => INTERVAL '30 days',
                              if_not_exists => TRUE);
    PERFORM create_hypertable('funding_rates', 'ts', chunk_time_interval => INTERVAL '30 days',
                              if_not_exists => TRUE);

    ALTER TABLE ticks SET (timescaledb.compress, timescaledb.compress_segmentby = 'symbol');
    ALTER TABLE orderbook_snapshots
      SET (timescaledb.compress, timescaledb.compress_segmentby = 'symbol');
    ALTER TABLE mark_prices SET (timescaledb.compress, timescaledb.compress_segmentby = 'symbol');

    PERFORM add_compression_policy('ticks', INTERVAL '7 days', if_not_exists => TRUE);
    PERFORM add_compression_policy('orderbook_snapshots', INTERVAL '3 days',
                                   if_not_exists => TRUE);
    PERFORM add_compression_policy('mark_prices', INTERVAL '7 days', if_not_exists => TRUE);

    PERFORM add_retention_policy('ticks', INTERVAL '365 days', if_not_exists => TRUE);
    PERFORM add_retention_policy('orderbook_snapshots', INTERVAL '30 days',
                                 if_not_exists => TRUE);
    PERFORM add_retention_policy('mark_prices', INTERVAL '365 days', if_not_exists => TRUE);
    -- candles and funding_rates are kept forever (small, needed for backtests).
  END IF;
END $$;

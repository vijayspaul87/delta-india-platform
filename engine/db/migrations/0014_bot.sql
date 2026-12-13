-- Auto-trading bot (engine/agents/setups/bot.py). One config row; every trade it takes,
-- paper (simulated on live prices, no orders) or live (an intent through Risk -> Execution).
CREATE TABLE IF NOT EXISTS bot_config (
    id              SMALLINT PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    mode            TEXT NOT NULL DEFAULT 'paper' CHECK (mode IN ('off', 'paper', 'live')),
    risk_usd        NUMERIC NOT NULL DEFAULT 5 CHECK (risk_usd > 0),
    max_trades_day  INT NOT NULL DEFAULT 3 CHECK (max_trades_day >= 0),
    entries         TEXT NOT NULL DEFAULT 'ready' CHECK (entries IN ('ready', 'ready_wait')),
    updated_by      TEXT NOT NULL DEFAULT 'migration',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO bot_config (id) VALUES (1) ON CONFLICT (id) DO NOTHING;

CREATE TABLE IF NOT EXISTS bot_trades (
    id           BIGSERIAL PRIMARY KEY,
    mode         TEXT NOT NULL CHECK (mode IN ('paper', 'live')),
    symbol       TEXT NOT NULL,
    side         TEXT NOT NULL CHECK (side IN ('buy', 'sell')),
    size         INT NOT NULL CHECK (size > 0),
    entry        NUMERIC NOT NULL,
    stop_loss    NUMERIC NOT NULL,
    take_profit  NUMERIC NOT NULL,
    risk_usd     NUMERIC NOT NULL,
    setup_id     TEXT NOT NULL,
    intent_id    UUID,
    opened_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at    TIMESTAMPTZ,
    exit_price   NUMERIC,
    result       TEXT CHECK (result IN ('tp', 'sl', 'closed', 'refused')),
    pnl_usd      NUMERIC,
    fees_usd     NUMERIC,
    note         TEXT
);
-- one open bot trade per symbol and mode
CREATE UNIQUE INDEX IF NOT EXISTS bot_trades_one_open ON bot_trades (symbol, mode)
    WHERE closed_at IS NULL;
CREATE INDEX IF NOT EXISTS bot_trades_opened_idx ON bot_trades (opened_at DESC);

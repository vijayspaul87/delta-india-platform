-- Autopilot (owner's request, 2026-12-17: "automate the trades based on paper and live journal
-- trades ... cut the loss and maximize profits ... paper trade BTC and XAUTUSD, keep things
-- separate"). engine/agents/autopilot + engine/autopilot/. PAPER only: no orders are sent.
-- Going live later is a separate, owner-approved step (step-up) through Risk -> Execution.

-- 1. A richer journal on every bot trade: why it was taken, how its SL / TP were designed,
-- what happened while open, why it closed and how far it went for / against (in R).
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS context JSONB;      -- why in: setup, trend, ATR, session...
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS plan JSONB;         -- SL / TP design: method, points, %, ATR, R
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS events JSONB NOT NULL DEFAULT '[]'::jsonb;  -- BE, trail moves
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS exit_reason TEXT;   -- tp / sl / be / trail / time / invalidated / manual
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS mfe_r NUMERIC;      -- best move for the trade, in R
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS mae_r NUMERIC;      -- worst move against it, in R
ALTER TABLE bot_trades ADD COLUMN IF NOT EXISTS r_mult NUMERIC;     -- result in R after fees

-- 2. One book per symbol: BTCUSD and XAUTUSD are kept apart (own caps, own exits, own record).
CREATE TABLE IF NOT EXISTS autopilot_books (
    symbol          TEXT PRIMARY KEY,
    mode            TEXT NOT NULL DEFAULT 'paper' CHECK (mode IN ('off', 'paper')),
    risk_usd        NUMERIC NOT NULL DEFAULT 5 CHECK (risk_usd > 0 AND risk_usd <= 100),
    max_trades_day  INT NOT NULL DEFAULT 6 CHECK (max_trades_day BETWEEN 0 AND 50),
    daily_loss_r    NUMERIC NOT NULL DEFAULT 3 CHECK (daily_loss_r > 0),
    loss_streak     INT NOT NULL DEFAULT 4 CHECK (loss_streak > 0),
    exits           JSONB,         -- learned exits (review); NULL = the symbol profile's defaults
    paused_until    TIMESTAMPTZ,
    pause_reason    TEXT,
    ready           JSONB,         -- the latest readiness check (review)
    updated_by      TEXT NOT NULL DEFAULT 'migration',
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
INSERT INTO autopilot_books (symbol) VALUES ('BTCUSD'), ('XAUTUSD') ON CONFLICT DO NOTHING;

-- 3. The playbook: which setup types the autopilot takes on each symbol (learned nightly).
CREATE TABLE IF NOT EXISTS autopilot_playbook (
    symbol      TEXT NOT NULL,
    setup       TEXT NOT NULL,
    state       TEXT NOT NULL CHECK (state IN ('learning', 'on', 'off')),
    trades      INT NOT NULL DEFAULT 0,
    avg_r       NUMERIC,
    win_rate    NUMERIC,
    pf          NUMERIC,
    reason      TEXT,
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (symbol, setup)
);

-- 4. Each nightly review, kept for history.
CREATE TABLE IF NOT EXISTS autopilot_reviews (
    id      BIGSERIAL PRIMARY KEY,
    ts      TIMESTAMPTZ NOT NULL DEFAULT now(),
    symbol  TEXT NOT NULL,
    report  JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS autopilot_reviews_ts ON autopilot_reviews (symbol, ts DESC);

INSERT INTO strategies (name, state, paused, description) VALUES
  ('autopilot', 'paper', FALSE,
   'Autopilot: takes the idea types that pay on each symbol (BTCUSD, XAUTUSD, separate books), '
   'designs SL / TP from structure and ATR, moves the stop to break-even and trails winners, '
   'cuts losers on time or a 4h trend flip, and learns its exits from its journal nightly. '
   'Paper only.')
ON CONFLICT (name) DO NOTHING;

-- Paper trades as the owner reads them (owner, 2026-12-27): one fixed size per symbol, 1,000 lots
-- of BTCUSD and 10,000 of XAUTUSD, so that dollars compare from trade to trade. Any other symbol
-- is shown at one whole coin ($1 a $1.00 move).
--
-- bot_trades keeps what was simulated (sized by risk) and stays the source for everything that
-- decides: guards, tuning, readiness. Size, P&L, fees and risk are scaled by the same factor, so
-- R is the same in both. A live trade is always its real size and real money.
-- Screens, reports, alerts and Jarvis read this view. A column added to bot_trades later has to be
-- added here too.
CREATE OR REPLACE VIEW bot_trades_shown AS
SELECT t.id, t.mode, t.strategy, t.symbol, t.side,
       CASE WHEN t.mode = 'paper' THEN s.lots ELSE t.size END AS size,
       t.entry, t.stop_loss, t.take_profit,
       CASE WHEN t.mode = 'paper' THEN round(t.risk_usd * s.lots / t.size, 4)
            ELSE t.risk_usd END AS risk_usd,
       t.setup_id, t.intent_id, t.opened_at, t.closed_at, t.exit_price, t.result,
       CASE WHEN t.mode = 'paper' THEN round(t.pnl_usd * s.lots / t.size, 4)
            ELSE t.pnl_usd END AS pnl_usd,
       CASE WHEN t.mode = 'paper' THEN round(t.fees_usd * s.lots / t.size, 4)
            ELSE t.fees_usd END AS fees_usd,
       t.note, t.entry_kind, t.filled_at, t.expires_at, t.trail, t.runner_managed, t.context,
       t.plan, t.events, t.exit_reason, t.mfe_r, t.mae_r, t.r_mult, t.lesson, t.tags
  FROM bot_trades t
  LEFT JOIN products p ON p.symbol = t.symbol
 CROSS JOIN LATERAL (
       SELECT CASE t.symbol WHEN 'BTCUSD' THEN 1000 WHEN 'XAUTUSD' THEN 10000
              ELSE greatest(1, round(1 / coalesce(nullif(p.contract_value, 0), 1)))::int
              END AS lots) s;

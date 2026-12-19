-- Bot strategy trades were closed without an R value, so the circuit breaker, the coach and
-- the pre-trade check counted only the autopilot's and Jarvis's trades (Jarvis build idea #1).
-- New closes set it (engine/agents/setups/bot.py); this fills in the past ones.
UPDATE bot_trades SET r_mult = round(pnl_usd / risk_usd, 3)
WHERE r_mult IS NULL AND closed_at IS NOT NULL AND pnl_usd IS NOT NULL AND risk_usd > 0;

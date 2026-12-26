-- The stopped bots are removed from the app (owner, 2026-12-26). Migration 0078 stopped them; now
-- their code is gone. Every trade they made stays in bot_trades (history, reviews, learning).
--
-- An open trade of a removed bot goes to the trade manager (engine/agents/setups/bot.py), which
-- closes it at its stop or target as they stand now. filled_at = now() so that the manager reads
-- candles from here on, not older ones against a stop that has moved since.
UPDATE bot_trades SET runner_managed = FALSE, trail = NULL, filled_at = now()
 WHERE closed_at IS NULL AND runner_managed
   AND strategy IN ('mtf_trend', 'ob_zones_tp', 'autopilot');

DELETE FROM strategy_state WHERE name IN ('mtf_trend', 'ob_zones_tp');
DELETE FROM strategies
 WHERE name IN ('mtf_trend', 'ob_zones_tp', 'confluence', 'confluence_strong', 'club_pullback',
                'missed_near', 'missed_reversal', 'missed_retest', 'missed_failed', 'frvp_poc',
                'smc_15m', 'smc_60m', 'autopilot');

-- The autopilot's cards still waiting for an answer are about something that is gone. Its tables
-- (autopilot_books, autopilot_playbook, autopilot_reviews) stay as history; nothing reads them.
UPDATE jarvis_proposals SET status = 'expired', decided_at = now()
 WHERE status = 'pending' AND kind IN ('go_live', 'live_risk', 'resume');

-- The pullback bot is gone too: its switch is off for good (the row keeps the risk per paper
-- trade and the settings of the manual setup cards). An open trade of it is still managed.
UPDATE bot_config SET mode = 'off', limit_entries = FALSE;

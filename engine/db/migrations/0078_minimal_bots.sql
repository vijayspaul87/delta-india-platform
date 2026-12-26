-- Test few things well (owner, 2026-12-26): the paper bots that lost, or did not hold, on bitcoin
-- 2020 to 2023 and 2025 to 2026 stop opening trades (docs/strategies/old_years.md and
-- tuning_2020_2026.md; engine/strategies/registry.py STOPPED). Left running: Confluence with room,
-- OB zones (trailing), OB bands, Claude's ideas, and the STRONG alerts' own record. Open trades keep
-- their stops, history stays, each has its switch in the app. Nothing that runs LIVE is touched.
UPDATE strategies SET paused = TRUE, updated_by = 'owner: fewer bots', updated_at = now()
 WHERE state = 'paper' AND NOT paused
   AND name IN ('mtf_trend', 'ob_zones_tp', 'confluence', 'confluence_strong', 'club_pullback',
                'missed_near', 'missed_reversal', 'missed_retest', 'missed_failed', 'frvp_poc',
                'smc_15m', 'smc_60m');
UPDATE autopilot_books SET mode = 'off', updated_by = 'owner: fewer bots', updated_at = now()
 WHERE mode = 'paper';
UPDATE bot_config SET mode = 'off' WHERE mode = 'paper';

# Daily desk check (the morning plan's first step)

Adapted from claude-trading-skills workflows/market-regime-daily and
skills/exposure-coach + drawdown-circuit-breaker (MIT): market risk first, then account risk,
then candidates.

1. regime for BTCUSD and XAUTUSD: zone, score, the one or two parts that drive it.
2. circuit_breaker for the autopilot (each book) and for all strategies: allowed / cooldown /
   halted, and until when.
3. Posture per symbol, combining both:
   - halted or cooldown -> "no new risk"; check the book is paused, pause it if not;
   - RISK_OFF -> "defensive": only setups with the trend; consider holding counter-trend
     setups off;
   - NEUTRAL -> "normal";
   - RISK_ON with crowded or euphoric funding -> "normal, watch for a flush".
4. Today's events (news calendar) that could flip the posture, with times in IST.
5. Then the plan: what you watch and what the owner should decide.

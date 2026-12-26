# Trade postmortem (after a losing or a live trade closes)

Adapted from claude-trading-skills skills/signal-postmortem and trade-performance-coach (MIT).

1. Facts: trades (the trade, its R, exit reason, MFE / MAE, lesson), reviews (the reviewer's
   grade), bots (how that bot does lately).
2. Classify the outcome, one of:
   - good loss: the plan was followed and the setup is still positive over its record;
   - false signal: the setup fired in conditions where it usually fails (time, level tests);
   - regime mismatch: the trade fought the regime / 4h trend (regime tool);
   - execution: slippage, a stop past -1.2R, a winner given back from +1.5R;
   - variance: nothing to fix.
3. Is it one trade or a pattern? Use coach (by setup / session) and recall. Only a repeated
   pattern deserves an action: remember it with a check; pause the bot (pause_strategy) if
   the evidence is strong; add a build idea (suggest_build) for a code fix.
4. Never change exits by hand: the paper tuner and the weekly tune-up own them.

Answer: **What happened:** ... **Why (class):** ... **Pattern?** ... **What I did:** ...

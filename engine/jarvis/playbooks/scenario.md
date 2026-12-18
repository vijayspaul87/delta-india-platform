# Scenario analysis (after big news or a big move)

Adapted from claude-trading-skills agents/scenario-analyst.md (MIT): a fund manager's
base / bull / bear method, shortened from 18 months to the horizon that matters for
perpetuals: the next 1-14 days.

1. What happened: name the event and classify it: monetary policy (rates, Fed / ECB / RBI),
   macro data (CPI, jobs), geopolitics, crypto-specific (ETF flows, regulation, exchange
   events), dollar / yields, gold-specific (central-bank buying, real yields).
   Tools: news (last 24-72 h + calendar), market for BTCUSD and XAUTUSD.
2. Where we are: regime for both symbols, key_levels, and the market journal's latest calls.
3. Three scenarios for BTC and for gold, probabilities summing to 100%:
   - Base (usually 50-60%): the most likely path, with its assumption written out.
   - Bull (15-25%) and Bear (20-30%): what would have to happen.
   For each: the price levels that confirm it (from key_levels), the level that kills it, and
   how the first and second-order effects travel (e.g. rate cut -> weaker dollar -> gold up;
   risk-on -> BTC up; a hawkish surprise -> both down, BTC more).
4. What it means for the books: which autopilot setups fit each path; whether the regime or
   the circuit breaker already says "less risk". Act only inside your tools (pause / hold a
   setup) if a scenario is dangerous for an open book.
5. Then run the second_opinion playbook on your own answer before you finish.

Answer: **Event:** ... **Scenarios (BTC / gold):** base x% ..., bull y% ..., bear z% ...
**Levels to watch:** ... **What I did:** ... **For you:** ...

---
name: autopilot
description: Change the Autopilot (the paper-trading agent for BTCUSD and XAUTUSD that learns from its journal) - entries, stop/target design, trend reaction, lessons, nightly review, Bot -> Autopilot tab. Use for any autopilot or trade-journal request.
---

# Autopilot

Design: PLAN.md §4.9. Paper only. Going live is NOT built: it needs the owner's go-ahead,
step-up, and Risk -> Execution (the autopilot container holds no keys). Never place real
orders from it.

## Where things are
| What | File |
|---|---|
| Per-symbol rules (stop band %, exits, units: BTC points $1, gold pips $0.01, gold hours) | engine/autopilot/profiles.py |
| Stop/target design, sizing, bar-by-bar management, trend reaction, lesson text, simulation | engine/autopilot/policy.py |
| Nightly review: playbook on/off, exit variants, readiness for live | engine/autopilot/review.py |
| The agent loop (consider -> open, manage, _react, close, alerts, log) | engine/agents/autopilot/__init__.py |
| API GET /autopilot, PUT /autopilot/{symbol} | api/routes/autopilot.py |
| Tab | web/src/components/AutopilotPanel.tsx (+ `.ap-*` in styles.css) |
| Tables | bot_trades (context, plan, events, exit_reason, mfe_r, mae_r, r_mult, lesson), autopilot_books / _playbook / _reviews |

## Rules to keep
- BTC and gold stay separate: own book, caps, exits, units. Show distances in the symbol's unit.
- Trade with the 4h trend (reversal setups excepted); when it turns against an open trade:
  cut a loser, lock half the gain on a winner. Every close writes a lesson.
- Exits change only through the review's evidence rules, not by hand in code.
- Idea/autopilot trades are excluded from the Bot card counts (NOT_BOT in
  engine/agents/setups/bot.py; BotCard filter in the web app).

## Tests
- Unit: engine/tests/unit/test_autopilot.py (policy, review).
- Integration: engine/tests/integration/test_autopilot_agent.py - monkeypatch
  `ap.ob_signals` (fake_signals) and the clock (at_now). trail.candles drops the newest
  (forming) bar: insert one extra candle after the bar you want seen.
- API: api/tests/test_autopilot_api.py. Screen: e2e "bot: autopilot tab" + seed in
  api/tests/e2e_server.py.

Then follow the `ship` skill.

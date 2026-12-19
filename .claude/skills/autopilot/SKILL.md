---
name: autopilot
description: Change the Autopilot (the trading agent for BTCUSD and XAUTUSD: paper, live once the owner turns it on; learns from its journal) - entries, stop/target design, trend reaction, lessons, nightly review, Bot -> Autopilot tab. Use for any autopilot or trade-journal request.
---

# Autopilot

Design: PLAN.md §4.9. Paper by default; a book goes LIVE only by the owner (readiness checks
pass + step-up). Live orders are ONLY order intents through Risk -> Execution (live.py,
origin `autopilot`): the autopilot container holds no keys and never calls Delta. Keep it so.

## Where things are
| What | File |
|---|---|
| Per-symbol rules (stop band %, exits, units: BTC points $1, gold pips $0.01, gold hours) | engine/autopilot/profiles.py |
| Stop/target design, sizing, bar-by-bar management, trend reaction, lesson text, simulation | engine/autopilot/policy.py |
| Nightly review: playbook on/off, exit variants, readiness for live | engine/autopilot/review.py |
| The agent loop (consider -> open, manage, _manage_live, _react, close, alerts, log) | engine/agents/autopilot/__init__.py |
| Live desk: entry intent (market + bracket), stop MODIFY, CLOSE_POSITION, fill status | engine/agents/autopilot/live.py |
| API GET /autopilot, PUT /autopilot/{symbol} | api/routes/autopilot.py |
| Tab | web/src/components/AutopilotPanel.tsx (+ `.ap-*` in styles.css) |
| Key levels learned from 1h swings (held / broke score, rebuilt nightly; table key_levels) | engine/autopilot/levels.py |
| Pullback setups (with-trend "pullback", "countertrend"), 90-day history replay (hist_* on autopilot_playbook) | engine/autopilot/pullback.py |
| Jarvis, the operator (triggers, task engine, tier-gated tools; Jarvis screen) | engine/jarvis/, engine/agents/jarvis, api/routes/jarvis.py, web/src/pages/Jarvis.tsx (docs/JARVIS.md) |
| Market journal (AI check-ins every 15 min, graded calls, scorecard; Journal -> Market) | engine/analysis/marketjournal.py, api/routes/checkins.py, web/src/components/MarketJournal.tsx |
| Tables | bot_trades (context, plan, events, exit_reason, mfe_r, mae_r, r_mult, lesson), autopilot_books / _playbook / _reviews |

## Rules to keep
- Entries pass the shared side guard (`side_guard` in engine/common/trading/entryguard.py:
  side cooldown, reversal lock, bounce filter; every strategy uses it; blocks are logged
  with `log_block` to entry_blocks) and the chase guard (SLIP_ATR);
  test fixtures put the signal's entry within 0.15 ATR of the last closed price.
- BTC and gold stay separate: own book, caps, exits, units. Show distances in the symbol's unit.
- Trade with the 4h trend (reversal setups excepted); when it turns against an open trade:
  cut a loser, lock half the gain on a winner. Every close writes a lesson.
- With-trend signals first (pick_signal). "countertrend" trades only after its 90-day replay
  pays (history_says_no); a replay that loses blocks any setup; a LIVE book takes only proven
  setups. Levels and the replay are rebuilt from data known at the time (no look-ahead).
- Jarvis tools stay in the tiers read / safe / paper / propose (tools.TIERS): paper tools change
  only paper books (live: less risk only) and must `record()` the change so it can be undone;
  anything that adds live risk is a `propose` card the owner approves through the autopilot
  route. A tool that adds risk by itself is a design change (docs/JARVIS.md §3), never just
  a new entry. The autopilot honours playbook holds (hold_until) on paper and live books. Tests: unit test_jarvis.py, integration
  test_jarvis_agent.py (fake Claude), test_jarvis_learning.py (checks, plan / report,
  posting) and test_jarvis_changes.py (paper tools, undo, proposals, ideas), unit + integration
  test_jarvis_desk.py (regime, circuit, pre-trade gate, coach; playbooks in
  engine/jarvis/playbooks/), integration test_jarvis_watch.py (chart watch, setup review;
  rules in engine/jarvis/watch.py), test_jarvis_book.py (its own paper book: guards, close
  with R, record, graded second opinions; engine/jarvis/book.py), web voice.test.ts, api
  test_jarvis_api.py, e2e "jarvis: ...". After changing the system prompt or
  a tool description, run `python -m engine.jarvis.bench` (real API, cents) and don't ship a
  lower score. Learning thresholds live in engine/jarvis/learn.py only.
- Exits change only through the review's evidence rules, not by hand in code.
- Anything that changes paper management must also work for live rows (mode 'live'): the
  stop moves on Delta via `desk.move_stop`, never only in the row. Test both
  (engine/tests/integration/test_autopilot_live.py fakes intents, fills and positions).
- LiveDesk is shared: Jarvis's live book uses it with origin / actor `jarvis`
  (engine/jarvis/book.py). A change to why_not / open / status must keep
  engine/tests/integration/test_jarvis_book.py passing too.
- Going live / more risk while live needs step-up and readiness (api/routes/autopilot.py);
  less risk never does. Live trades are covered by the TrailManager skip in trail.py.
- Idea/autopilot trades are excluded from the Bot card counts (NOT_BOT in
  engine/agents/setups/bot.py; BotCard filter in the web app).

## Tests
- Unit: engine/tests/unit/test_autopilot.py (policy, review).
- Integration: engine/tests/integration/test_autopilot_agent.py - monkeypatch
  `ap.ob_signals` (fake_signals) and the clock (at_now). trail.candles drops the newest
  (forming) bar: insert one extra candle after the bar you want seen.
- Pullbacks / levels: engine/tests/unit/test_pullback.py (synthetic waves),
  engine/tests/integration/test_autopilot_pullbacks.py (gates, agent, review stores hist_*).
- API: api/tests/test_autopilot_api.py. Screen: e2e "bot: autopilot tab" + seed in
  api/tests/e2e_server.py.

Then follow the `ship` skill.

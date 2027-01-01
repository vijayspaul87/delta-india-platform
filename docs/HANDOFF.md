# Handoff: where things stand (2026-12-20)

Read this first in a new session, then PLAN.md (the spec: its §0 rules and §8 security
checklist always apply), docs/JARVIS.md (Jarvis), docs/GO_LIVE_PLAN.md (the agreed live plan)
and the top of CHANGELOG.md. History: docs/archive/ (the old running log, the first roadmap,
the phase 2-5 acceptance runbooks) and docs/archive/CHANGELOG-to-2026-12-16.md.

**Server mode (owner confirmed 2026-12-18):** the VPS runs PRODUCTION on purpose (red
"LIVE · REAL MONEY" banner). Don't flag it again. The code default stays testnet (PLAN §0);
Jarvis's own book stays paper until the owner turns it live.

## What runs where

- **Server** (Indian VPS, tradearena.co.in, behind a Cloudflare Tunnel): everything in Docker.
  Deploy: the app's Settings -> Deployments (or `/deploy` in Mattermost), or on the server
  `bash scripts/server.sh update`. A new server after a loss: `infra/vps/recover.sh`
  (docs/SERVER_RUNBOOK.md §11). The owner's shortcut there is `ta <command>` (= server.sh).
- **A Mac or Linux machine** (testnet): `bash scripts/bootstrap.sh --user NAME` sets up tools,
  `.env` (random local passwords and Web Push keys, never API keys) and starts everything;
  then `bash scripts/local.sh status | logs | down`.
- The agents: engine/common/agents.py (one list; a test keeps the scripts and compose in step).

## What is built (pointers, newest first)

- **Quality trades only on paper** (engine/analysis/paperquality.py, migration 0094, on by default; owner, 2027-01-02): only `conviction_4h` and
  `confluence_wide` open paper trades; other bots, Claude's ideas and Jarvis's paper book wait, their signals scored in `entry_blocks`. Paper
  only: entry_block asks it for mode 'paper' alone.
- **7m is the entry timeframe, 3m is used nowhere** (the owner, 2026-12-30; migration 0090): the chart's choices, Jarvis,
  OB zones and the pullback alerts (engine/analysis/entry.py: 7m EMA, 15m filter). Don't bring 3m back. The study of ways to
  set the pullback stop (fixed %, ATR, own or lower timeframe swing, on 3m to 1h, 2020 to 2026) lost after fees with every one of them.
- Stored candles are compared with Delta's again for 72 h (market_data `recheck_candles`, at the start and hourly;
  `candles_revised` in its health): Delta corrects candles after publishing them.
- Reversal patterns on the chart (engine/analysis/chartpatterns.py, web/src/patterns.ts, layer "Patterns"): information
  only, tested no better than random (docs/strategies/chart_patterns.md). Don't make a bot or a score out of them.
- The stopped bots' code is removed (PLAN §4.9, migration 0079: autopilot, pullback bot, MTF trend, OB
  zones 1:4, Confluence 2R / STRONG, Club, missed ideas, FRVP, smart money). Their trades, alerts, chart
  layers and lab rows stay. The `autopilot_*` tables are left in the database, unused.
- Only 3 bots are under test on paper since 2026-12-26 (registry KEPT, migration 0078); judge
  each at 30+ closed trades with the worst-drop check on Bot -> Overview. Don't add bots before that.
- Tuning on 2020-23, tested on 2025-26 (docs/strategies/tuning_2020_2026.md): `confluence_wide` runs on
  paper; judge it at 30+ closed trades.
- The bots on 2020 to 2023 (2026-12-26, engine/analysis/oldyears.py, docs/strategies/old_years.md):
  autopilot, Confluence, the missed ideas, FRVP and smart money 15m / 1h lost in every year.
- Idea desk (2026-12-26, engine/analysis/ideadesk.py, engine/strategies/rules.py): Claude writes
  strategies nightly, code tests them, survivors are paper traded and judged by 30+ paper trades and a
  95% not-luck test that counts every idea tried. Conditions include funding and open interest
  (docs/strategies/idea_desk.md). Next: a card to take a PROVEN idea live needs its own runner in the
  strategy_runner agent (Risk -> Execution); not built, nothing is proven yet.
- Build list 8-29 (2026-12-26): position-risk cap (`max_position_risk_pct`, `position_risk_mode`, warn by
  default), entry tags (engine/analysis/entrytags.py), Bybit auto-load. The filters and early
  break-even the reviews ask for were tested and left out: docs/strategies/entry_filters.md.
- Searched 48 simple rules for a third quality-book strategy: none held up (docs/strategies/quality_book.md);
  do not retest them on the same prices.
- Older-prices score (engine/analysis/longcheck.py): on the Strategies cards, from the weekly tune-up.
- Quality book (engine/analysis/qualitybook.py, docs/strategies/quality_book.md): the bots under
  test. The paper tuner, the
  tune-up and copy to live now also need a gain on older prices (tuneup.check_older); the server needs
  about two years of BTCUSD 1m candles for it (`server.sh history 770`).
- `server.sh learn` fills the learning screens now and prints a report the owner can paste here.
- STRONG, calm month (2026-12-28, engine/analysis/calm.py, `conviction_calm`, docs/strategies/calm_month.md): paper;
  judge at 30+ closed trades beside `conviction_4h`. Don't tune its window. Chart: "Strong" layer. Alert wording:
  engine/common/signaltext.py (a new signal kind needs a name there; a test checks).
- Trade box on the charts (2026-12-31, engine/analysis/tradebox.py, web/src/indicator/tradeBox.ts): the running STRONG or
  PROBABLE as a green and red box. "One signal" (web/src/oneSignal.ts) is how every chart starts: all other layers off; a new
  layer with its own signs belongs in its `NOISE` list. A PROBABLE against a running STRONG is not sent (alertroute.against).
- Reversal notice (engine/analysis/trendturn.py, `strong.turned`): 4h trend against the running STRONG; never make it close the trade
  (tested, worse: strong_4h.md section 7).
- Stop alert (engine/analysis/stopalert.py, `strong.stop`): tells the owner the plan's stop moved; words only, it never moves a stop
- Second chance (engine/analysis/secondchance.py, `signal.again`): one new entry per running STRONG, off the phone when the owner is in
  that symbol (positions / orders). Tested: strong_4h.md section 8; only the first dip, later ones are worse.
- Confirmation test (engine/analysis/confirm.py): beside STRONG, with STRONG's stop; chart and phone alerts, never an order. It replaces
  nothing until the owner approves (docs/strategies/confirm_signal.md).
- Only STRONG and PROBABLE alerts (2026-12-31, engine/common/alertroute.py, migration 0091), on by default: PROBABLE = the best 30m
  confluence (`is_strong`); STRONG = the 4h alert only. No setup or weaker idea reaches
  the phone or Mattermost; "no alerts" is therefore normal between those. Switch: Settings > Alerts.
- STRONG needs 4h AND 1h (2026-12-28, `needs_1h`); else a WAIT. The 1h alone or as the base trend was tested and is worse:
  docs/strategies/strong_4h.md sections 4-5, do not re-test on the same prices.
- Exit scoreboard (2026-12-27, engine/analysis/scoreboard.py): shows, never decides. Don't let evolve.py use it.
- Self-improvement (2026-12-27, engine/analysis/evolve.py): off until the owner turns it on; one test takes
  10 weeks to 6 months. Don't widen what it may try or loosen evolve_rules.py without a new walk over old prices.
- Alerts learn daily from their graded results (2026-12-27, engine/analysis/alertlearn.py): holds back only,
  per kind and symbol; research lessons must hold on later calls. STRONG uses 4h exits since then
  (docs/strategies/strong_4h.md): judge `conviction_4h` at 30+ closed trades, months away.
- Morning verdict card (engine/analysis/morning.py, 06:00 IST, no AI) and Claude's send / hold
  review of STRONG alerts (engine/analysis/conviction.py `ask_claude`, `market_calls.review`).
  After a few weeks: ask Jarvis for the conviction board and see whether the held ideas lost.
- Paper apart from live: the challenge (History -> Challenge, engine/analysis/challenge.py), the
  nightly paper tuner (engine/analysis/papertuner.py, writes `strategies.paper_params` only) and
  the Weekly review page (`/review`, api/routes/review.py) with Undo and the live suggestions.
  Strategies -> Settings edits the paper and the live set apart; proven paper settings become a
  copy-to-live card (engine/analysis/papertolive.py: 10 paper trades + the backtest rule).
- AI spend pill (web/src/components/AiSpend.tsx, `GET /jarvis/budget`): on the chart's top
  line at 1500 px and wider, otherwise in the pop-out 💬 button with Explain / Ask
  (`web/src/components/Dock.tsx`, on every page but Jarvis's own).
- What's happening (engine/analysis/story.py, web/src/components/ChartStory.tsx): the chart's
  💡 Explain popup, `GET /market/story`, Jarvis `chart_story` and quick answer kind `story`;
  rules only, free. "Ask Jarvis for more" opens the chart chat (AI) via the `ta:chart-ask`
  window event.
- Big orders (engine/analysis/bigflow.py, web/src/bigflow.ts, chart layer "Big orders"):
  walls from the market data agent's full local book every 30 s (`book_walls`, 0062) and big
  trades from `ticks` grouped per second; `GET /market/bigflow`; Jarvis `big_players`.
- Chart chat (web/src/components/ChartChat.tsx, on Charts and the full-screen chart tab,
  not on multi-chart panels): floating, draggable window; `POST /jarvis/ask` with
  `chart: {symbol, res}` (api/routes/jarvis.py `ChartAt`, `CHART_RULE`, `chart_text`).
  The full-screen tab now switches symbol in place (it used to reload the page).
- `what_if_app` (Jarvis read tool, engine/common/trading/whatif.py): the owner's own closed
  trades, also placed on Delta itself, replayed under the app's rules (guard stop / target,
  trailing, part profit) against what happened. The owner asked for it to judge a manual
  trade caught by a spike; the real data is on the server, so they ask Jarvis there.
- Risk page `leave_external_positions` (off by default): the guard and the global trail /
  part-profit switches skip positions opened on Delta itself.
- Whole-code review (CHANGELOG "whole-code review" and "order safety"): findings fixed, and
  the owner's 8 decisions of 2026-12-20 built (dead-man bus ping, 60 s expiry of approved
  entries, kill `flatten_wanted` polled by Execution, Risk `account_data_fresh`, refused
  closes retried then `close.failed`, step-up to remove a stop, web split by screen), except:
  - **One-minute-late bar decisions: measured, NOT changed.** Live readers drop the newest 1m
    candle as "forming" though stored candles are closed, so live acts a minute after the lab
    assumes. Measured 2026-12-20 (lab idea / club / SMC rows, entry at the bar's close vs
    one minute later, same stop and target, after fees): no consistent cost. BTC club
    +0.313R -> +0.317R (53 trades), confluence -0.032 -> -0.012, smc_60m -0.160 -> -0.136;
    worse only on smc_15m (-0.40 -> -0.43; gold -1.02 -> -1.22) and BTC reversals
    (-0.024 -> -0.068). Differences are noise-sized; the owner decides whether to change it.
  Smaller findings still open: partial-close retry keys in the web app, useQuery polling
  (no dedupe / visibility pause), order-line drag edge cases, refresh reviving an idle
  session, CF-Connecting-IP trusted from any peer, GitHub Actions pinned by tag.
- Smart money (SMC) layer and its lab rows; graded chart debates. Research candles (2 years BTC 1m)
  are not in the repo: reload with `engine/scripts` history loaders if a study is repeated.
- P&L on the locked phone, opt-in per device (Settings > Alerts; PLAN §7 exception).
- Jarvis's free brain: quick answers, built-in rules and answers learned every night from the
  owner's questions, no AI (JARVIS.md §8b). Jarvis in Hindi and Kannada (§8a).
- Time Machine odds on the ticket; Risk: minimum stop distance, minimum reward : risk from the
  price now, daily loss counting the stops (PLAN, Risk section).
- Your own trades: trail stop, part profit, report card, losing-hours guard; bots: edge check
  (JARVIS.md §9a for how Jarvis sees and controls each).
- Jarvis (docs/JARVIS.md): thoughts on events, tools by tier (read / safe with undo / paper /
  trade through Risk -> Execution / propose cards), its own book, backtest lab, deploy flow,
  voice and screen commands.
- AI trade reviews and the market journal (§4.10-4.11), news,
  strategies + backtests (§10), TradingView webhooks, the web app and phone PWA (§7).

## Remind the owner (carried over; ask whether each is done, then drop it)

1. Settings > Alerts on the phone -> "P&L on the lock screen" (fixed 28 Dec: high urgency, "Send it now", last send shown); in a few days
   check the Jarvis page's "Questions Jarvis answers free".
2. `ta bybit-load` then `ta bybit-check` (both should say CLOSE); `ta tardis-check 2026-12-01`.
3. `ta frvp-backtest` (and `90`) output; daily candles for BTCUSD and XAUTUSD so the regime
   has ~220 daily closes; `ta backfill XAUTUSD 60` for gold's levels and ideas.
4. Jarvis deploy flow end to end against real GitHub (SERVER_RUNBOOK "Jarvis deploy flow").
5. Set the renewal date on the Server page; GO_LIVE_PLAN §5 open decisions.
6. Mac <-> phone access (Chrome Remote Desktop, or SSH from Termux: compare key fingerprints).

## Owner environment and rules

- Keys and secrets live only in the owner's `.env` (server: owned by `tradearena`, mode 600).
  Never ask for them in chat.
- Owner tests in Chrome; on the Mac the repo is under `~/trading/deltaexchange/`.
- Alerts: Mattermost and ntfy (owner's choices), Web Push (VAPID), Healthchecks.io.
- Work on `main`, ask before each push (CLAUDE.md); the `ship` playbook before delivering.
- Never touch `kaggle-qwen.ipynb`.

## Dev loop in a cloud session

`bash scripts/check.sh` (python), `bash scripts/check.sh web`, `bash scripts/check.sh all`
(+ Playwright on desktop, Android and iPhone viewports). Integration tests need
`DELTA_TEST_PG_DSN` and `DELTA_TEST_REDIS_URL`; the script sets them in a Claude cloud
session. The e2e server (`uv run python -m api.tests.e2e_server`, port 8765, user `e2e`, code
from `GET /__e2e__/totp`) runs the real API and agents against a fake exchange: the
`screenshot` playbook uses it to show screens.

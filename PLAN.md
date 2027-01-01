# Delta Exchange India — Multi-Agent Trading Platform

> Build plan and spec. Put this file in the repo root (or paste it into Claude Code) and build phase by phase.

---

## 0. Instructions for the coding agent

- Build **one phase at a time** (Section 12). Finish each phase's acceptance criteria and tests before starting the next.
- **Testnet only** until Phase 6 is signed off. Production base URL must never be the default.
- Never write code that enables, calls or needs **withdrawal** endpoints.
- Never commit secrets. All secrets come from AWS Secrets Manager (local dev: `.env` that is git-ignored).
- Only the **Execution agent** may hold the trade-enabled API key or call order endpoints.
- Every order — bot or manual — goes **Risk agent → Execution agent**. Nothing bypasses risk.
- Before writing any Delta API integration, read the official docs at https://docs.delta.exchange (use the India section) and confirm endpoint paths, WebSocket URLs, channel names, auth signing, and rate-limit weights. Do not guess them.
- Write tests alongside code (pytest / vitest). Keep a `CHANGELOG.md` and update this file if the design changes.

---

## 1. Key decisions

| Area | Choice |
|---|---|
| Exchange | **Delta Exchange India** (separate accounts, keys and product IDs from Global) |
| REST base (prod) | `https://api.india.delta.exchange` |
| REST base (testnet) | `https://cdn-ind.testnet.deltaex.org` (testnet site: testnet.delta.exchange) |
| API keys | Testnet keys work only on testnet; prod keys only on prod |
| Exchange location | Matching engine in AWS Tokyo, but Delta India only accepts **Indian IPs** in key whitelists → host engine in **AWS ap-south-1 (Mumbai)** (see §9) |
| Engine language | **Python 3.12**, asyncio, uvloop, stdlib json (engine/common/jsonx.py; orjson dropped 2026-12-18 over unfixed advisories) |
| Official client | `delta-rest-client` (wrap it; add our own async layer where needed) |
| UI language | **TypeScript**, Vite + React SPA served by the Control API (same origin), installable **PWA** for web + phone (was Next.js; changed in Phase 5, see §7) |
| Message bus | Redis Streams |
| Database | Postgres 16 + TimescaleDB |
| Control API | FastAPI (REST + WebSocket to UI) |
| Deploy | Docker Compose on one EC2 (start), CI via GitHub Actions |
| Alerts | Mattermost incoming webhook, Web Push, ntfy (important + critical) |

---

## 2. Architecture

```
                 ┌──────────── Delta Exchange India (REST + WebSocket) ────────────┐
                 │                                                                  │
        public + private WS                                               order REST calls
                 │                                                                  │
        ┌────────▼────────┐                                              ┌──────────┴─────────┐
        │ Market Data agt │                                              │  Execution agent   │  ← only trade key
        └────────┬────────┘                                              └──────────▲─────────┘
                 │ publishes ticks/candles/orderbook/account events                 │ approved orders
                 ▼                                                                  │
   ════════════════════════════ Redis Streams (event bus) ═══════════════════════════════════
        ▲            ▲               ▲                ▲                ▲              ▲
        │            │               │                │                │              │
  Strategy agents  Allocator     Risk agent     Reconciliation    Alert agent    Control API (FastAPI)
  (signals only)   (sizing)      (veto + kill)  (vs exchange)     (Mattermost/   ── Cloudflare Tunnel ──► React PWA  
                                                                   Push/ntfy)                              (web + phone)
                          Postgres/TimescaleDB ← all agents persist state, orders, fills, audit log
```

Signal path: `Strategy → Allocator → Risk → Execution → Delta`
Manual path: `UI → Control API → Risk → Execution → Delta`
Webhook path: `TradingView alert → Control API /inbound → Risk → Execution → Delta` (§6 notes)

---

## 3. Repo structure (monorepo)

```
/engine
  /common          config, logging (secret masking), redis bus, db, delta client, rate limiter,
                   clock, agents.py (the one list of agents), trading/ (trail, report card,
                   time machine, guards)
  /agents          one process each: market_data, risk, execution, reconciliation,
                   strategy_runner, alerts, news, setups, reviewer, jarvis;
                   metrics (shared health); allocator (placeholder, §4.3)
  /analysis        AI trade reviews and the market journal (§4.10-4.11)
  /jarvis          Jarvis: tools, quick answers, free brain, lab, codeflow (§4.13, docs/JARVIS.md)
  /strategies      strategy classes (shared by backtest, paper, live)
  /backtest        event-driven simulator, fee/slippage/funding models, reports
  /db/migrations   numbered SQL migrations
  /scripts         backfill, deployer, data checks (Bybit, Tardis), admin helpers
  /tests           unit + integration
/api               FastAPI control API (auth, orders, positions, history, strategies, Jarvis,
                   push, server, ws feed, audit)
/web               Vite + React PWA (TypeScript); built to static files served by /api under /app
/infra
  docker-compose.yml, docker/ (engine image), postgres/, monitoring/
  vps/             server setup and recover.sh (docs/SERVER_RUNBOOK.md)
  cloudflared/, terraform/   placeholders (the tunnel is set up by token; no AWS)
/scripts           bootstrap.sh (new machine), local.sh, server.sh, check.sh
/docs              HANDOFF (start here), JARVIS, SERVER_RUNBOOK, GO_LIVE_PLAN, archive/
.github/workflows  ci.yml (lint, types, tests, e2e, image, audits), claude.yml
PLAN.md  CHANGELOG.md
```

---

## 4. Agents spec

Each agent is its own process/container, talks only via Redis Streams + Postgres, has a health heartbeat, and restarts cleanly from DB state.

### 4.1 Market Data agent
- One public WS connection: ticker, `ob_l1`/`ob_l2`/`ob_updates`, trades, `mark_price`, candlesticks, `funding_rate`, `product_updates`, `system_status` (confirm names in docs).
- One authenticated WS connection: orders, positions, margins, user trades.
- Heartbeat / ping-pong per docs; auto-reconnect with exponential backoff.
- **After any reconnect: fetch full REST snapshot** (orders, positions, order book) before trusting deltas again.
- Normalize → publish to Redis → write ticks/candles to TimescaleDB.
- Maintain product metadata cache (product_id ↔ symbol, tick size, contract size).
- *Implementation notes (Phase 2, from the docs and live testnet):* market data uses the public WS endpoint and account channels the private one. Order book resync uses a fresh `ob_updates` snapshot (full depth, sequence + CRC32 checksum verified) rather than the REST L2 endpoint. REST `/v2/history/candles` is the authoritative candle source: live candles are verified against it every minute and outages are backfilled from it. Outages and resyncs are recorded in `data_gaps`.

### 4.2 Strategy agents
- Common interface; same class runs in backtest, paper and live:
```python
class Strategy:
    name: str
    symbols: list[str]
    def on_candle(self, candle) -> list[Signal]: ...
    def on_tick(self, tick) -> list[Signal]: ...      # optional
    def on_fill(self, fill) -> None: ...
# Signal(strategy, symbol, side, size_hint, confidence, stop_loss, take_profit, ts)
```
- Strategies emit **signals only**. No API access, no keys.
- Lifecycle state per strategy: `research → backtested → paper → live_small → live` (stored in DB, changed only via UI with 2FA).

- *Implementation notes (strategy runner, built early at the owner's request):* `engine/agents/strategy_runner` holds no keys; for each registered strategy (`engine/strategies/registry.py`: `mtf_trend`, `ob_bands`) that is in paper/live_small/live and not paused it evaluates the strategy on stored 1m candles (mark price when stored) when a bar of its entry timeframe closes, with the same `evaluate()` the backtester uses. Orders are intents with origin `strategy:<name>` (Risk -> Execution): entry (limit at the signal price or market; size = equity x risk % / (stop distance x contract value), capped), then a reduce-only stop-market order on the exchange triggered by mark price, moved by `modify` for break-even/trailing; a refused stop closes the position (never unprotected). Exits: trend turning, fixed target, time limit; the position disappearing (stop, kill switch, manual) resets to flat. State in `strategy_state` (restart-safe), log in `strategy_events`. One strategy per symbol (enforced on start); pausing never needs step-up and keeps managing a held position. No allocator yet: each strategy sizes itself. One strategy per symbol counts only strategies that send real orders (on a live server Paper is simulated in the bot ledger, so several may paper-trade one symbol). OB strategies may take their zones from a higher timeframe (`zone_minutes`): each entry bar sees only zone bars closed by its own close; `ob_zones_7m` uses 30m zones with 7m entries.

### 4.3 Allocator agent
- Merges/nets conflicting signals, sizes positions (fixed fractional / volatility-target), respects per-strategy capital allocation.
- Respects manual-position rule: per symbol, setting "bots may / may not trade where a manual position exists".

### 4.4 Risk agent (veto power)
- Checks every order intent: max order size, max position per symbol, max total exposure, max leverage, daily loss limit, max open orders, liquidation-distance minimum, correlated exposure, order-rate limit.
- Rejects with a reason (stored + shown in UI).
- **Kill switch**: cancel all orders, close all positions, pause all strategies. Triggerable from UI, chat command (authenticated, not built yet), or automatically (loss limit, reconciliation mismatch, stale data).
- Limits stored in DB; raising a limit requires re-auth in UI.
- **Trailing stops and part profit** (`engine/common/trading/trail.py`, each reconciliation
  cycle; through Risk -> Execution: the stop by a MODIFY, origin `trail`, only towards profit
  and never past the mark; part profit by a reduce-only CLOSE_POSITION, origin `partial`).
  - *Your own positions: by choice.* The "Trail stop" / "Part profit" boxes on an order
    (Trade page, phone sheet, chart card; need a stop-loss, not reduce-only) or on a position
    (Positions page, `PUT /positions/{symbol}/plan`) write `position_plans` (migration 0053;
    one row per symbol and side; NULL = follow the Risk page switches `my_trail_all` /
    `my_partial_all`, which also make the boxes start ticked). A plan waits for its order to
    fill and ends when that position closes or turns around (or after 7 days unfilled).
  - Trail rule: stop to entry plus fees (0.1%) at +`order_trail_be_r` R (1), then
    `order_trail_atr` x ATR(`order_trail_minutes`) (2 x 15m) behind the best price from
    +`order_trail_after_r` R (1.5), never closer than 0.5R.
  - Part profit: once the mark is +`order_partial_r` R (1), close `order_partial_pct` % (50),
    once per position (a size too small to split is skipped and said so). Delta's bracket
    "closes the entire position" (docs: Place Bracket order), so it keeps covering the rest.
  - *Live bot / Jarvis trades and bot paper trades:* the global rule (`trailing_stop`,
    `trail_atr` x ATR(`trail_minutes`) from +`trail_after_r` R).
  - *Never:* positions a strategy holds (it trails its own stop).
- **Your report card and losing hours** (`engine/common/trading/report.py`, `GET /stats/mine`,
  History -> Report card): your round trips (opening order not a bot / Jarvis /
  strategy) by IST hour, weekday, symbol, side, 4h trend (EMA 50 / 200) and hold
  time; net = gross minus estimated maker / taker fees (funding not tracked); per trade the
  planned entry (limit, else the mark when sent), entry slippage, stop-exit slippage and R
  (from the order's bracket stop). Hours with 3+ trades and a net loss are suggested as
  `bad_hours`; `bad_hours_mode`: warn (preview's `bad_hour`; the ticket needs "Trade anyway")
  or block (Risk check `bad_hours` refuses your new risk in those hours; reduce-only and bots
  pass).
- **Edge check** (`engine/common/trading/edge.py`, hourly in the setups agent; Bot page):
  last 20 closed bot_trades R of each strategy vs the ones before (>= 30): flagged when the
  recent average is < 0 and more than 1.5 standard errors below the record. `edge_guard`:
  off / alert / pause (strategies.paused; Jarvis alerts only); once a week per
  strategy (`edge_checks`, migration 0054); `edge_guard_skip`.
- **Weekly tune-up** (`engine/analysis/tuneup.py`, Sundays 00:30 IST in the setups agent, in
  the background; `server.sh strategy-tuneup`; migration 0065): each strategy with a settings
  form is backtested on the last 180 days (shorter if less history, at least 60), then one
  setting at a time is moved (trail, break-even, fixed target, value-area filter, strong close).
  A variant wins only with >= 30 trades, >= +0.05R per trade after fees, better in both halves
  of the window and a drawdown no more than a quarter deeper, and then only if it also gains
  >= +0.05R (>= 30 trades, same drawdown rule) on the prices before the window, up to 730 days back
  (`check_older`; not enough older candles = no change); the best winner is a Jarvis card
  (`strategy_params`, 7 days) with the numbers, approved through PUT /strategies/{name}/params
  (step-up when the strategy trades). Never applied on its own. Results in `strategy_tuneups`.
  Jarvis: `strategy_tuneup` (read).
- **Alert learning** (`engine/analysis/alertlearn.py`, setups agent, daily from 20:00 UTC, no AI;
  migration 0083): per alert kind and symbol over 90 days, right / failed / missed / loss avoided and
  R after fees (`market_calls.r`), one trade at a time. Losing (>= 20 trades, average below 0, t <=
  -1.28): doubted there at once (`alert_trust`, key `kind:symbol`; its calls say WAIT, a STRONG one is
  not sent; undo on the Jarvis screen, after which only newer calls count). A doubted kind whose ideas
  made >= +0.10R over >= 10 trades since: `alert_trust` card. Research ideas that held become
  `alert_lessons`: used only when the calls after them (>= 15 trades) lost too; off on Bot -> Ideas or
  by undo. It only holds back: past results did not find better ideas (docs/strategies/strong_4h.md).
  Jarvis: `alert_learning` (read), `doubt_alert_kind` (safe).
- **Self-improvement** (`engine/analysis/evolve.py`, rules in `evolve_rules.py`, setups agent, daily, no
  AI; migration 0084; docs/strategies/self_improvement.md): behind the owner's switch (`GET / PUT
  /review/evolve`, off by default), PAPER ONLY. `confluence_wide` and `conviction_4h` test one exit
  step at a time: each new paper trade replayed with the old and the new exits, looked at after 20 and
  40 trades (t >= 1.64, >= +0.05R), then watched for 20 more and taken back when worse. The stop always
  exists and only moves toward profit; no target, size or side is ever tried; open trades keep the
  exits they were opened with. Off = the bots' own exits. Jarvis: `self_improvement` (read),
  `pause_self_improvement` (safe), `propose` kind `self_improve`.
- **Exit scoreboard** (`engine/analysis/scoreboard.py`, table `exit_ideas`, migration 0085, setups agent
  after each closed 4h candle, no AI; `GET /review/scoreboard`): every idea of those two bots, traded or
  not, replayed with its own exits and each one-setting change. Measured only: `evolve.py` never reads
  it, because switching on this evidence did worse on old prices (docs/strategies/self_improvement.md).
  Running ideas count at the price now; "clearly ahead" needs 8 weeks and t >= 3.5 with each week as one
  piece of evidence. Jarvis: `exit_scoreboard` (read).
- **STRONG, calm month** (`engine/analysis/calm.py`, strategy `conviction_calm`, migration 0087; docs/strategies/
  calm_month.md): PAPER ONLY. Takes every STRONG idea (`exit_ideas`, sent or not) while the 28-day spread of hourly
  closes is at or below its one-year median; not known (under 90 days of it) = no trade. STRONG's exits, never tuned
  by the self-improvement engine. The reviewer agent downloads the hourly history once a day (public prices). Alert
  `signal.calm` only when an earlier STRONG runs and this bot is free; otherwise the STRONG alert says "calm month".
- **Only STRONG and PROBABLE alerts** (`engine/common/alertroute.py`, table `alert_route`, `GET/PUT /push/route`, migration 0091;
  owner, 2026-12-31), ON by default: the Alert agent sends `signal.strong` / `signal.calm` and PROBABLE
  (`signal.confluence` with `strong`, setups `is_strong`) that say BUY or SELL, and their results; every other `setup` / `signal.*` is only logged (`alert_log.channels` = `{app: skipped ...}`), graded and
  learned from as before. No other kind is ever held, and an alert goes out when the check fails.
  PROBABLE on old prices, after fees (idea_trades, no funding): BTC 685 days 83 trades +0.02R (t 0.1), gold 201 days 33
  trades -0.14R (t -0.6): not proven, sent because the owner asked.
- **STRONG on the chart** (`engine/analysis/strongsignals.py`, `GET /market/strong-signals`): both strategies' signals
  with entry, stop, exit, result and BUY / SELL / WAIT now. Jarvis: `strong_signals` (read).
- **Reversal patterns on the chart** (`engine/analysis/chartpatterns.py`, `GET /market/patterns`): information only, no
  alert, score or trade uses them (docs/strategies/chart_patterns.md). Jarvis: `chart_patterns` (read).
  The trade box (2026-12-31, `engine/analysis/tradebox.py`, `GET /market/trade-box`) draws the newest running STRONG or
  PROBABLE as a green and red box on every timeframe; information only, it places nothing. Jarvis: `trade_box` (read).
  One signal (owner, 2026-12-31, `web/src/oneSignal.ts`): a chart starts with only that trade; every other layer is off and
  comes back with the chip "One signal". The box at the top repeats that trade (BUY / SELL / WAIT), never its own opinion.
  One direction at a time: a PROBABLE against a running STRONG stays in the app (`alertroute.against`) and out of the box.
  Reversal notice (2026-12-31, `engine/analysis/trendturn.py`, alert `strong.turned`, sent by the reviewer's 10-minute round): a closed
  4h candle with the trend against the running STRONG, once per trade; information only. Leaving or switching there was tested and is worse.
  The MACD pane (12 / 26 / 9, 2026-12-28) is information only too (docs/strategies/macd.md). Jarvis: `macd` (read).
  Stop alert (2026-12-31, `engine/analysis/stopalert.py`, alert `strong.stop`, checked every minute by the setups agent): the stop of a
  running STRONG passed the entry, then once per further first risk. It names the owner's own stop on Delta. Words only.
  Second chance (2026-12-31, `engine/analysis/secondchance.py`, alert `signal.again`): the first time the 1h trend comes back during a
  running STRONG, a new entry with its own stop; `in_trade` (a live position or a waiting entry order) keeps it in the app.
  Confirmation test (2026-12-31, `engine/analysis/confirm.py`, tables `confirm_settings` / `confirm_watches`, migration 0092): STRONG once
  closed 7m candles agree. It keeps STRONG's stop. Chart and phone alerts
  (`signal.confirm`, migration 0093), paper results, no bot, no order; backtested about as good as STRONG, not better.
- **Alert text** (`engine/common/signaltext.py`): every signal's phone text is call, strategy, entry, stop, exit, why.
- **Older-prices score** (`engine/analysis/longcheck.py`): the weekly tune-up also backtests each
  strategy's live settings on the prices before its window (`strategy_tuneups.base.older`, with the
  settings tested in `.tested`, size left out). `/strategies` returns it as `older`; the Strategies
  cards, the weekly summary (a warning for a strategy live with real money that lost there), Jarvis
  `strategy_tuneup` and the strategy of the week use it. It never pauses anything.
- **Paper tuner** (`engine/analysis/papertuner.py`, daily 20:30 UTC / 02:00 IST in the setups
  agent, never at the same time as the weekly tune-up; migration 0069): strategies in the paper
  state only. The weekly tune-up's search and its rules (`tuneup.passes`, then `tuneup.check_older`) on the PAPER settings;
  the winner is written to `strategies.paper_params`, never `params`, in one transaction with its
  row in `paper_tuning_log` (before, after, evidence; unique per strategy and UTC day). `undo`
  restores the settings from before if nothing changed them since; an undone change is not made
  again for 30 days. `paper_tuning_runs`: one row per pass. Jarvis: `paper_changes` (read),
  `paper_undo` (paper tier).
- **Paper and live settings** (`strategies.paper_params` / `params`): the Strategies page edits
  either. `PUT /strategies/{name}/paper-params` writes the paper ones only (same validation,
  audited; step-up only where paper sends testnet orders). Any change to them restarts
  `paper_updated_at` (migration 0073).
- **Copy to live** (`engine/analysis/papertolive.py`, after the nightly paper tuner): paper settings
  that differ from live become a `strategy_params` card when they have >= 10 closed paper trades
  since `paper_updated_at` with a positive average R after fees AND beat the live settings in the
  backtest by `tuneup.passes` and on older prices by `tuneup.check_older`. Symbol, risk % and max contracts are never copied. Never applied on
  its own; a rejected card waits 30 days.
- **Weekly review page** (`/review`, api/routes/review.py): `GET /review/weekly` (paper changes with
  evidence, the last pass, pending `strategy_params` cards, the Claude models in use), `POST /review/paper/{id}/undo` (paper
  settings only: no step-up, audited). A live suggestion is approved through
  `POST /jarvis/proposals/{id}/approve` -> PUT /strategies/{name}/params (step-up when the strategy
  trades); the page has no other way to change a live setting.
- **What a lot is worth** (`engine/common/trading/lots.py`): from Delta's `contract_value` and `tick_size`, always with
  the move it is for; checked against `unrealized_pnl` of an open position; the Risk page's calculator uses the
  dry-run `POST /orders/preview`, never a real test order.
- **Bot phases** (`engine/analysis/botjourney.py`, `GET /bot/journey`, Bot -> Overview "Where each bot
  is"): the loop trade -> check -> improve -> prove read from the records (tuner log and runs, copy-to-live
  proof, pending cards), and one history per bot of every settings change (tuner, by hand, approved card,
  on / off, Jarvis's pause) with the paper result before and since it. "better" / "worse" only with >= 10
  closed trades on both sides. Bots without a settings form (Confluence with room) are not tuned, and it
  says so. Read-only. Jarvis: `bot_journey`.
- **The challenge** (`engine/analysis/challenge.py`, migration 0068): the app's graded BUY / SELL
  calls (2R target, -1R stop, 0 when neither within 48 h; WAIT is not a trade) against the
  owner's own closed trades that had a planned stop, both in R before fees. A leader is named
  from 10 graded trades a side. Each closed trade within 60 min of an app call on the same symbol
  and side is a duel (`challenge_duels`, one alert). Screen: History -> Challenge
  (`GET /stats/challenge`); Jarvis: `challenge_board` (read).
- **Morning verdict** (`engine/analysis/morning.py`, reviewer agent, 00:30 UTC / 06:00 IST, with or
  without AI): one `verdict.morning` alert (info: Mattermost) with yesterday's duels (India day),
  the 30-day scoreboard, who is ahead and why, and at most one pending decision (a live
  `strategy_params` card, else a model switch of the last day, else a paper change that can be
  undone). Once a day by a Redis nx key; not sent after 06:30 UTC. Reads only. Jarvis:
  `morning_verdict` (read).
- **Quality trades only** (`engine/analysis/paperquality.py`, `GET/PUT /bot/paper-quality`, Bot -> Overview, migration 0094, on by
  default): a new paper trade is allowed only for the strategies that earned on old and new prices, one at a time per symbol
  (STRONG goes first). The rest are logged and scored. It is never asked for a live trade.
- **Quality book** (`engine/analysis/qualitybook.py`, `GET /bot/quality`, Bot -> Overview): a
  selection of existing paper trades (MTF trend, Club), one open per symbol, first filled first;
  no second ledger, no daily quota. Members are those positive before AND inside the tuning period
  on two years of candles (docs/strategies/quality_book.md). The morning card has its line. STRONG
  alerts are paper-traded as `conviction_4h` by the setups agent (within 3 min, once, not when Claude
  held them), watched beside the book. Migration 0074. Jarvis: `quality_book` (read).
- **Missed ideas** (`engine/analysis/ideareplay.py`, `idea_results`, migration 0081, Bot -> Ideas): the
  setups agent replays every idea alert on 1m candles (stop, 2R or 48 h, paper fees); `GET /bot/ideas`
  adds up the ones no paper bot took, by type and 4h trend. Display and learning only. Jarvis:
  `missed_ideas` (read). Each is also replayed with room, as `confluence_wide` trades (stop 4x, a quarter of
  the size, trailing; `room_*`, migration 0082): break-even stops and part profit did not help on two years, room
  did (docs/strategies/exits_2026-12.md); not proven as an edge.
- **Bots under test** (owner, 2026-12-26: few things, tested well): registry `KEPT` = `confluence_wide`,
  `ob_zones_7m`, `ob_bands` are the quality book's members; `STOPPED` were switched off on paper by
  migration 0078 (never a live one) and are folded away in the app. The worst-drop check
  (`engine/analysis/worstdrop.py`, `expected.json`) says whether a bot's paper record is still normal.
- **Shadow account** (`engine/common/trading/shadow.py`, `GET /stats/shadow`, History -> Report card,
  Jarvis `shadow_account`): own closed trades replayed under fixed rules, read-only.
- **Confluence with room** (`engine/analysis/widestop.py`, strategy `confluence_wide`, migration 0077): the
  30m confluence idea with a 4x stop, no target and a 1R trail, paper only, beside its parent; a row in
  the lab, on Bot -> Ideas (on / off) and watched on the quality book card.
- **Bots on unseen years** (`engine/analysis/oldyears.py`, `GET /bot/old-years`, Bot -> Overview):
  `engine/scripts/old_years.py` runs every strategy (default settings) over Bybit's 1m bitcoin candles
  of June 2020 to November 2023 and writes `old_years.json`; the card shows R by year, marks "lost
  every year" (100+ trades, t <= -2, every year negative) and offers Pause. Nothing pauses by itself.
  Jarvis: `old_years` (read).
- **Idea desk** (`engine/analysis/ideadesk.py`, `GET /bot/desk`, Bot -> Claude's ideas): every night
  on spare Claude usage, or on request, the deep model reads a chart pack and writes strategies in a
  fixed rule language (`engine/strategies/rules.py`: data, never code). Code tests each on up to two
  years of candles after fees: 50+ trades, +0.10R, both halves positive, still positive with the stop
  and exits 25% tighter / wider, then the last 180 days (15+ trades, +0.05R), of which Claude is told
  only pass or fail. A bitcoin idea on price alone must also have earned +0.05R over 50+ trades from
  April 2020 to November 2023 (Bybit's ready-made 5m candles, 3 hours ahead of UTC, loaded once by
  the session). Funding is charged at each settlement (BTC 8h, gold 4h) in tests and on the paper
  record. Passed ideas are paper traded as `ai_idea_<id>` (8 at most) by the setups agent
  with the tested exits, no AI needed. 12+ trades at -0.20R or 30+ without profit retires one; 30+
  at +0.10R with t >= 2 AND a Deflated Sharpe Ratio of 95% (`not_luck`: the bar rises with every idea
  ever put on paper) is called proven. Conditions also read Delta's funding (24h average, rank in 30
  days) and open interest (% change), hourly, at least 10 min old (`Chart.flow`; two years are
  downloaded by the session, then the market data agent's 5m series keeps it live). PAPER ONLY: no path to live settings or orders. Sessions
  run in their own process (`python -m engine.analysis.ideadesk <run>`). Migration 0076. Jarvis:
  `idea_desk` (read), `ask_idea_desk` (safe), `test_strategy_idea` (paper).
- **Conviction score** (`engine/analysis/conviction.py`, reviewer agent every 10 min): both
  sides of each symbol scored out of 7 (4h trend required; 1h, 15m, key level, Claude's signal
  within 30 min, funding not crowded against). 5+ with the 1h trend = STRONG: phone alert
  (`signal.strong`); 5+ without it = a WAIT alert (`needs_1h`: once per side in 4 h, graded, never traded, no Claude call); 4 MEDIUM:
  graded only. Exits from the 4h chart: stop 1.5 ATR, no target, from +1R a stop 5 ATR behind the best
  price (docs/strategies/strong_4h.md); graded with that trail for up to 60 days. One STRONG at a time
  per symbol; no daily cap. One whose record loses is held without asking Claude. Before a STRONG alert is sent, one Claude call (`ask_claude`: the market
  journal's model, fallback included) sees that record and answers send / hold with a reason: hold =
  graded only, not sent; off, failed or over 90 s = sent, labelled "not reviewed by Claude". Stored in
  `market_calls.review` (migration 0072). Jarvis: `conviction_board` (read; the reviews and the
  R of the held ideas).
- **Claude's signals** (`engine/analysis/marketjournal.py`, reviewer agent): every check-in
  (10 min per symbol, BTCUSD and XAUTUSD; 30 min while the plan's 5-hour window is >= 70 % or a
  weekly one >= 85 %; cap AI_CHECKIN_DAILY_LIMIT 300) also returns signal BUY / SELL / NO_TRADE
  with entry and stop, by the strategy of the week only (`strategy_of_week`: best worse-half avg
  R in the last tune-up, >= 30 trades, positive in both halves; default ob_zones_7m). A BUY /
  SELL with the stop on the right side and the entry within 0.5 % of the price, not the same side
  within an hour and 0.3 %, is saved as a `market_calls` row (source `signal.claude`, target 2R,
  graded like every alert) and published as `signal.claude` (ideas channel). A doubted kind
  (`alert_trust`) is saved as WAIT and not sent. Jarvis: `claude_signals` (read).
- **Nightly research** (`engine/analysis/research.py`, Jarvis agent, from 20:00 UTC = 01:30 IST,
  retried hourly for 6 h; migration 0066 `research_runs`): turns the plan's spare Claude usage
  into tested ideas. Runs only while the 5-hour window is < 50 % and every weekly window < 70 %.
  Claude gets a summary of the graded alert calls (`market_calls`, 2R target = +2R, stop = -1R)
  and closed trades (`bot_trades.r_mult`) of the last 120 days and writes up to 5 ideas per
  round (2 rounds; round 2 sees round 1's results), each a filter in a fixed vocabulary (alert
  kind / strategy, symbol, side, UTC hours, weekdays, call, timeframes agreeing / against,
  confidence) with skip / only. Code tests each: it HOLDS only with >= 20 records kept, >= 10
  left out and >= +0.10R per trade better than the baseline in both the older and the newer
  half. Nothing is applied at once (an alert idea that holds is tested on later calls, alert
  learning above): the result goes to Mattermost (`jarvis.research`), the morning plan
  and Jarvis's `research_notes` (read); acting on it uses the existing safe `doubt_alert_kind`
  or a card for the owner.
- **Jarvis's free brain** (`engine/jarvis/brain.py`, docs/JARVIS.md §8b, migration 0056): after
  the quick answers, the Time Machine, built-in rules for read tools and answers learned every
  night (code only) from the owner's AI-answered questions (typed or spoken): a wording asked
  2+ times and answered with the same read tools becomes free. Open questions and anything
  needing a non-read tool always go to the AI.
- **Stop and target checks** (Risk page "Stop and target checks"; Risk checks in
  `engine/common/trading/risk.py`): `min_stop_pct` (default 0.05%): a stop-loss closer than
  that to the entry is refused (`min_stop_distance`); `min_rr` (default 0 = off): with both a
  stop and a target, target / stop distance from the price the order fills at now (limit,
  else stop price, else the mark) must reach it (`min_reward_risk`; the preview shows it as
  `rr_now`); `daily_loss_at_stops` (default off): today's loss + what every open position
  would lose at its stop (no stop: `default_stop_pct`) + this order's risk to its stop must
  stay under the daily loss cap (`daily_loss_at_stops`). Lowering a min or switching the last
  one off loosens (step-up).
- **Position-risk cap** (`max_position_risk_pct`, default 1; `position_risk_mode` off / warn / block,
  default warn): what the whole position on a symbol (open + resting + this order) loses at its
  stop, as % of equity (no stop: `default_stop_pct`; 5% slack). Warn: PositionGuard sends
  `guard.position_risk` for any open position past it, whoever opened it, again when it grows by
  a tenth. Block: Risk also refuses the order (`position_risk`; fails closed without equity).
  Strategy entries carry no stop yet and are exempt: they are sized at 1% at most. Nothing is
  closed automatically. A higher cap or a softer mode loosens (step-up).
- **Time Machine** (`engine/common/trading/timemachine.py`, `POST /stats/odds`, the line under
  the ticket preview and phone order sheet, Jarvis `odds` / `pre_trade_check`; idea from
  day-trader-skill, MIT): 5-minute bars of the last 60 days; 10,000 replays of `hours` (1-24,
  default 8) built from past bars at the same time of day (+-2 slots, seed 19), stop checked
  before target in a bar; reports target first / stop first / still open, average R and the
  same plan run on each real past day. The verdict is by average R (< 0.05R no edge, < 0.15R
  leans, else strongly), not target-first vs 1/(1+R), which leans toward the stop over short
  horizons for a random walk. A simulation, not a prediction; needs 5+ days of candles.
  The chart's trading band shows both sides before a side is picked, as a small chip (Odds Nh, L x%,
  S y%) that a click opens to the full line (`POST /stats/odds/both`:
  the band's stop / target distances as a long and as a short from the mark, one bar load;
  asked when the distances or symbol change and otherwise every 30 s while the page is
  visible; the better side is marked only when its average R is 0.05R+ ahead; Jarvis
  `odds_both_sides`).
- **Clubbed strategy** (`club_pullback`; removed 2026-12-26): a 30m confluence idea counted only
  with the last 4h candle on its side of the EMA 50 and the last 4h structure break against it.
  2 years of BTC: 53 trades, +0.31R; it did not hold on 2020 to 2023 (docs/strategies/old_years.md).
- **Smart money concepts** (`engine/analysis/smc.py`, `GET /market/smc`, the chart's **SMC**
  layer, Jarvis `smc`; concepts as in the open-source smart-money-concepts library, MIT idea,
  own code): on the chart's own timeframe (1m to 4h), closed bars only. Swing highs / lows (3
  bars each side, known 3 bars later); a close through the last unbroken swing = BOS (same side
  as the structure) or CHoCH (structure changes side); fair value gaps (3-bar gaps of at least
  0.15 ATR, filled by a close beyond the far edge); liquidity sweeps (a wick through a swing
  that closes back); premium / discount = above / below the middle of the latest swing range.
  Signal: with structure up, the first dip into an open bullish gap formed after the last swing
  low that closes bullish back above the gap's bottom; stop under the gap and the bar (+0.2
  ATR), targets 2R / 4R; sells mirror; one signal per gap; score /3 (+1 discount / premium half,
  +1 after a sweep of the other side within 20 bars). Ideas for manual orders: the order card's
  SMC row has Use (fills the order sheet's stop / target; the owner still holds to confirm, Risk
  -> Execution as always) and Debate. A live signal shows in the band even when Ideas is folded.
  Measured (2026-12-20, 2 years of BTC 1m, 8 months of gold, the signal's stop, 2R, stop to
  entry at +0.8R, fees + GST): losing on every timeframe (BTC 15m -0.40R, 1h -0.15R per trade;
  about break-even before fees), with the 4h trend or an OB idea no better. So: the backtest
  lab tests SMC 15m / 1h / 4h and 1h with the 4h trend (EMA 50 of 4h closes); the band's SMC
  row shows the newest lab verdict and the paper record under the signal (`record` in GET
  /market/smc; Jarvis `smc` adds it); and the setups agent paper-trades every fresh 15m / 1h
  signal as strategies `smc_15m` / `smc_60m` (migration 0058; no alert; on / off on the Ideas
  screen; not bot strategies).
- **Bull vs bear debate** (`engine/jarvis/playbooks/debate.md`, TradingAgents idea, Apache-2.0,
  own words): Jarvis's second opinion on every bot open (setup trigger) and the order card's
  **Debate** button (`POST /jarvis/debate`: symbol, side, entry, stop, optional target, source;
  queues one thought) argue the bull case and the bear case from tool facts (pre_trade_check,
  regime, 4h trend, levels, smc, odds), then judge: a hard-rule bear point wins outright, close
  calls are CAUTION. Five phone lines: Bull, Bear, Verdict (AGREE / CAUTION / DISAGREE, still
  graded against the trade), Proves it wrong, Watch. Same one thought as before, slightly longer
  answer; it never places or changes orders. Chart debates are graded too (`jarvis_debates`,
  migration 0058): the verdict is stored when the thought ends, then every 10 minutes the plan is
  replayed on the 1m candles after it (target first: AGREE right; stop first: DISAGREE right;
  CAUTION counted; neither in 3 days: expired at the last close; R before fees; no target given
  = 2R). Jarvis `debates` and its record show the score.
- **Jarvis on these** (docs/JARVIS.md §9a): read tools `report_card`, `edge_check`, plans in
  `positions`; safe (undoable) `my_position_plan` (trail / part profit ON), `tighten_my_guards`
  (stricter only), `pause_strategy`; looser only by proposal cards `risk_limits` / `plan_off`
  (migration 0055), approved through PUT /risk-limits and PUT /positions/{symbol}/plan. Every
  new feature is wired to Jarvis the same way (CLAUDE.md).
- **Stop-loss rule** (`require_stop_loss`): every order that adds risk must carry a bracket stop-loss on the protective side of its price (or a bracket trail). Reduce-only closes and modifies are exempt, and so are strategy-runner entries (the runner places its exchange stop on the fill and closes the position if that stop is refused). Off on testnet by default; switching it off needs re-auth.
- **Stop-loss / take-profit defaults** (Risk page): `reward_risk` (take-profit distance per 1 of stop distance; entered as "risk : reward", e.g. 2 : 10 = 5), `default_stop_pct` (stop distance from the entry) and `auto_bracket_alerts`: TradingView entries that arrive without a stop-loss / take-profit get them, priced from the limit price or the latest mark; a stop sent in the alert is kept and sets the take-profit distance. The ticket uses the same ratio and offers "stop-loss at the default". Changing the ratio never needs re-auth; widening the stop or switching auto-brackets off does.
- **Live defaults** (`DELTA_ENV=production`): stricter code defaults apply under any owner overrides: order size 50 contracts, 2,500 USD per order and per position, 5,000 USD total and correlated exposure, leverage 10x, daily loss 50 USD, 10 open orders, price band 2%, mark age 10 s, 10 orders/min, stop-loss required. Raised on the Risk page with re-auth. Go-live plan: `docs/GO_LIVE_PLAN.md`.

### 4.5 Execution agent (only trade key)
- Places / modifies / cancels orders; supports market, limit, stop-market, stop-limit, bracket (TP/SL), post-only, reduce-only, time-in-force.
- **Idempotency**: every intent has a client order ID; never double-send.
- Handles partial fills, rejects, retries with backoff, rate-limit budget (shared weighted limiter).
- Tags every order with origin: `manual` | `<strategy_name>` | `external`.
- **Dead-man switch**: if heartbeat to exchange/bus is lost beyond threshold → cancel all open orders (also check Delta's own cancel-on-disconnect option in docs). A planned stop is not a loss (owner, 2026-12-31: a restart must not touch live orders): Execution's last act is `ttl: 0`, Delta's documented way to disable the heartbeat, and the next start arms it again. After a crash or with the bus lost, orders are cancelled after 60 s (owner, 2026-12-31; it was 30), set on the execution service in the compose file. It stays armed after a crash, with the bus lost, or with a kill switch flatten unfinished; if Delta does not take the `ttl: 0` the critical alert `deadman.pause_failed` says to check the stops.

### 4.6 Reconciliation agent
- Every few seconds: compare DB state vs exchange (orders, positions, wallet).
- Detect orders placed outside the platform → record as `external`.
- Mismatch → critical alert; persistent mismatch → trigger kill switch.
- *Implementation notes (Phase 3):* intents live in `order_intents` (idempotent on `idempotency_key`; `client_order_id` = intent UUID hex, 32 chars) and move `pending_risk → approved|rejected → submitting → done|failed|unknown`; each move is a single-winner conditional update. Streams: `trade.intents` → Risk, `trade.approved` and `trade.control` (kill) → Execution, `trade.outcomes`, `alerts`. On an uncertain outcome (timeout/5xx/crash mid-submit) Execution looks the order up by client order ID and never resends; still unknown → `unknown`, settled by Reconciliation. Dead-man: Delta's `POST /v2/heartbeat/create` with `cancel_orders` (TTL 30 s), acknowledged every 10 s only while the bus is reachable, plus a local cancel-all if the bus is lost for 30 s. Reconciliation corrects the DB to the exchange every cycle; consecutive position mismatches → critical alert (2) → kill switch (6). Daily loss = wallet balance + unrealized PnL (Delta's wallet balance excludes open PnL). Pausing strategies on kill arrives with the strategy runner (Phase 5).

### 4.7 Alert agent
- Consumes events, routes by severity:
  - **Info** → Mattermost (fills, signals, daily summary)
  - **Important** → Web Push (position opened/closed, risk reject, agent restart)
  - **Critical** → ntfy urgent priority (kill switch, liquidation risk, reconciliation mismatch, engine down, new-device login, GuardDuty finding)
- External heartbeat to Healthchecks.io every minute (alerts even if server is dead).
- *Implementation notes (Phase 4):* each severity also goes to the lower-severity channels (critical = Mattermost + Web Push + ntfy), so one missing channel never silences an alert. ntfy gets important alerts at priority 4 and critical at 5 (urgent), so the phone gets them without the tunnel or Web Push; unlike Pushover's emergency mode, ntfy does not repeat until acknowledged. Duplicates (same kind and subject) within 60 s are suppressed. Agents that have reported health and then stay silent for `ALERT_AGENT_DOWN_S` raise *agent down*; while any is down Healthchecks gets `/fail` pings. Every alert is stored in `alert_log` with the per-channel result. Chat alerts go to a Mattermost incoming webhook instead of a Telegram bot (owner's choice, 2026-12-10); the message format is Slack-compatible, so a Slack webhook URL also works. Pushover was replaced by ntfy the same day, so every channel is free.
- *One message per event (2026-12-19):* an alert Jarvis comments on (a bot trade opening, a chart move / level / regime change, the owner's own position) is held up to `ALERT_JARVIS_WAIT_S` (90 s) and sent once, with Jarvis's view in the same card (`payload.jarvis`; plain-text channels append it). Jarvis sends `jarvis.pass` at once when it will not comment (off, cooldown, budget, not the owner's position, task failed), so the plain alert goes out without waiting; a slow view (past the wait) still goes out, as its own message. Held alerts are sent on a stop, never dropped; danger alerts (kill, liquidation, reconciliation, agent down) never wait. 0 = the old two messages.
- *AI bill (2026-12-19):* every AI call outside Jarvis's tasks (market check-ins, trade reviews and questions, the weekly digest, the analyst) is stored in `ai_usage` (purpose, model, tokens, cost); `server.sh jarvis-spend` adds it to Jarvis's own spend for the day's whole bill.
- *Price alerts (2026-12-17):* the owner sets price levels per symbol (full-screen chart's trading panel, `/price-alerts`, table `price_alerts`, at most 50 active). Every 5 s the alert agent compares the latest mark with the previous check's: a level crossed fires once (important: Mattermost, Web Push, ntfy) and is then marked triggered. An alert places no order, so no step-up; adds and deletes are audited.

- *Clear calls on signal alerts (2026-12-23):* every signal alert that has an entry opens with a
  plain **BUY / SELL / WAIT** call (engine/analysis/verdict.py) from the 15m / 1h / 4h / 1d
  trend report: WAIT when the 4h or 1d trend is against the idea, when half or fewer of the
  timeframes agree, or when the 1h RSI is stretched; confidence (★) from how many agree. The card
  shows a table (trend, RSI 14, price vs EMA 20/50 per timeframe), and its colour follows the
  call: green BUY, red SELL, amber WAIT. **One alert per idea:** signals on the same candle
  that say the same thing (same symbol and side) go out as one, the strongest kind first, with
  "Also seen" listing the others; a signal like one sent in the last hour (same symbol and side,
  entry within 0.3 %) is not sent again. Merged signals are still paper-traded and are kept in
  `alert_log` as `merged`. Signal alerts watch every market data symbol alike
  (`SIGNAL_SYMBOLS`, empty = all `MD_SYMBOLS`); the bot still trades only `TRADE_SYMBOLS`.
- *Every call graded (2026-12-23):* each call is kept in `market_calls` (entry, stop, 2R target)
  and graded on 1m candles: target, stop, or "time" after 48 h. Then a `signal.result` alert
  rates it **✅ PASSED / ❌ FAILED / ⌛ NO RESULT** with the reason in words (when the target or
  stop was hit; for a WAIT, whether waiting saved a loss or missed a move). Each new alert
  shows the record of its kind (how often FOLLOW calls reached 2R, how often WAIT was right).
  Jarvis reads it all with `call_scorecard`.

### 4.7b News agent (read-only)
Public RSS / Atom feeds → headlines that may move BTC / ETH (crypto, forex / macro, major
world events), scored by a keyword list into notable / major; stored in `news_items` for the
Dashboard; new major ones to the ALERTS stream (rate-limited). No keys; never trades.
Alerts are read in a self-hosted Mattermost (compose profile `chat`) on the phone app.

### 4.8 (Optional, later) LLM analyst agent
- Traded symbols: TRADE_SYMBOLS (default BTCUSD) limits the bot and the strategies; charts,
  alerts and manual orders still cover every MD_SYMBOLS symbol.
- Bot analysis (engine/analysis/paper.py): per-strategy results of closed bot trades in R,
  splits and the gap to the latest backtest; Bot -> Analysis and the AI analyst's snapshot.
- Economic calendar (engine/agents/news/calendar.py): key US releases in `econ_events`;
  alerts 30 min / 5 min before and at release; BTC fast-move alerts. Optional own Mattermost
  channel (MATTERMOST_BTC_WEBHOOK_URL). Read-only.
- Summarizes news/sentiment into a score feature. Read-only. Never places orders.

### 4.9 Autopilot agent (built 2026-12-17, removed 2026-12-26)
Two paper books (BTCUSD, XAUTUSD) that took the ideas by a playbook. It lost in every year from
2020 to 2023 (846 trades, -0.23R; docs/strategies/old_years.md) and did not hold in tuning, so the
owner had it removed with the other stopped bots. What stayed: its trades (bot_trades, the Journal
and old reviews), its tables (never dropped), key levels (§4.12), the readiness checks
(engine/analysis/record.py: 50+ trades, +0.10R after fees, PF 1.3, both halves positive, drawdown
<= 10R, last 20 positive) and the live desk Jarvis's own book uses (engine/jarvis/livedesk.py:
market + bracket, stop MODIFY only towards profit, CLOSE_POSITION, all through Risk -> Execution).

**Bots removed 2026-12-26** (owner: "remove the stopped bots code"; migration 0079): autopilot,
the pullback bot, `mtf_trend`, `ob_zones_tp`, `confluence`, `confluence_strong`, `club_pullback`,
`missed_*`, `frvp_poc`, `smc_15m`, `smc_60m`. Left: `confluence_wide`, `ob_zones_7m`, `ob_bands`,
Claude's ideas, Jarvis's own book and the STRONG alerts' record. Every alert, chart layer and lab
row stays: only their paper trading is gone. Open trades of removed bots keep their stop and
target; the trade manager in the setups agent runs them to their exit. The deployer removes the
old autopilot container.

---

### 4.10 Reviewer agent: the analyse step of the loop (2026-12-18)
The platform's loop is run -> analyse -> get better -> build -> run. The reviewer is "analyse".
- Every trade is reviewed by the AI analyst (engine/analysis/tradereview.py) when it opens
  and when it closes: live trades (grouped from fills, journal key = opening fill id) and
  paper trades (bot_trades, key `paper:<id>`). Live bot trades
  are covered by their fills, not reviewed twice.
- One Messages API call per review, no tools, a fixed JSON schema: grade A-D, verdict,
  analysis, one improvement, tags from a closed list (with/against trend, location, stop too
  tight/wide, gave back profit, let winner run ...). Input: the trade's facts, the strategy's
  record and earlier reviews (so a repeating lesson is called out), the latest digest, the
  market snapshot of /ask. Everything is data inside <data>, never instructions.
- Order: closed trades first, then live, the rest; at most 4 a minute and
  AI_REVIEW_DAILY_LIMIT (60) a day; a failed review is retried after 30 min. Reviews of live
  trades are posted (`trade.review`); the rest stay in the journal.
- Daily digest (AI_REVIEW_DIGEST_UTC, 19:00 UTC = 00:30 IST): the last 7 days of reviews,
  tallied (grades, tags with their R, by strategy), turned into at most 3 changes (what, why
  with the evidence, where) and what to keep. Stored in improvement_digests, posted
  (`trade.digest`), fed to later reviews and to /ask. The changes are proposals: the owner or
  a Claude session builds them.
- Questions are kept too: Mattermost `/ask` answers and the app's "Ask the analyst" go to
  Journal -> Analysis; `/ask trade <key> ...` and "Ask about this trade" stay on the trade.
- Tables: trade_reviews (one open and one close review per trade, plus questions),
  improvement_digests (migration 0037). API: GET /reviews, GET /reviews/feed,
  POST /reviews/{key}/analyze, /reviews/{key}/ask, /reviews/ask, /reviews/digest (shared
  daily limit with /ask, audited, no step-up: nothing here can place an order).
- Read-only: the reviewer container holds no Delta keys, only ANTHROPIC_API_KEY and/or
  CLAUDE_CODE_OAUTH_TOKEN. Off without both.
- Which Claude (2026-12-23, owner's choice, personal use): the one-shot calls (reviews,
  analyst, market journal, screen reader, translations) go through the owner's Claude plan
  with `claude -p --output-format json [--json-schema]` when CLAUDE_CODE_OAUTH_TOKEN is set
  (AI_BACKEND auto|cli|api; engine/common/claudecli.py). Each call runs with no tools, in an
  empty folder, with only the plan's token in its environment (never the API key or a Delta
  key); its cost counts as $0. A failed call goes to the API when a key is set.
- Model choice and fallback (2026-12-23): each AI task's model is a setting (config.py, `.env`);
  names, prices and the chain live only in `engine/common/models.py` (a test keeps names out of
  the rest). `engine/common/modelswitch.py` sends the same request to the next model of the chain
  (Opus -> Sonnet -> Haiku; from the last one upwards) only when a model is gone: the API's 404
  `not_found_error`, or a `claude -p` run that ended with 404 before any model answered. Never on
  rate limits, bad requests or refusals, never outside the chain, never from the plan to the paid
  API. Stored in `model_switches` (migration 0070). The weekly check
  (`engine/analysis/modelcheck.py`, Sundays 01:00 IST) lists the Models API and reports gone,
  retiring and newer models (`model_checks`, one `models.weekly` alert, a card on `/review`). It
  runs in the reviewer because the setups container holds no Claude key. Nothing changes a model
  setting except the owner. Jarvis: `model_status` (read).
- Jarvis on the plan too (owner, same day): a thought is ONE `claude -p` run whose only tools
  are Jarvis's own, served by engine/jarvis/mcpserver.py (MCP over stdio, started by claude for
  that task) and allowed by name (`--allowedTools mcp__jarvis`, `--tools ""`,
  `--strict-mcp-config`). The server runs them through the same `run_tool` (tier table, news
  rule, never an order) and logs each as a step; the owner's note comes back with the next tool
  result; "answer now", the round limit and a cancel stop the thought (a cancel kills the run).
  The MCP config holds the database address, so it is written 0600 in /tmp and removed after.
  The model benchmark (bench.py) stays on the API key. Jarvis's health tool says which is in
  use, and when the plan was connected and must be reconnected (a year).
- Plan usage on screen (2026-12-23): `claude -p` runs with `--output-format stream-json`;
  its rate-limit events (5-hour and weekly windows: % used, reset time) and each run's tokens
  are kept in Redis (engine/common/claudeusage.py). The top bar shows "Claude 5h 23%" in place
  of the dollar pill when the plan is on; its tooltip has the windows, resets and today's calls
  and tokens. Jarvis's health tool reports the same.
- Connecting the plan from the app (Settings -> Claude plan, no SSH): POST /claude-plan/connect
  (step-up) inserts a claude_connect row (migration 0063); the host-side deployer runs
  `claude setup-token` in the engine image in a pseudo-terminal (engine/scripts/claudeconnect.py),
  puts the sign-in link in the row, waits up to 10 min for the code the owner posts
  (POST /claude-plan/{id}/code, step-up), types it in, writes the token straight into .env
  (600) and restarts api, reviewer and jarvis. The token never reaches the database, a log, an
  argv or the app; the one-time code is cleared as soon as it is used. GET /claude-plan for
  the state; cancel any time.

### 4.11 Market journal: ask every 15 minutes, check, learn (2026-12-18)
The reviewer agent also keeps a journal of the market itself (engine/analysis/marketjournal.py).
- Every `AI_CHECKIN_MINUTES` (15) per symbol in `AI_CHECKIN_SYMBOLS` (BTCUSD, XAUTUSD) the
  analyst gets the same five questions: what the market is doing and why; the important levels
  and where a good trade would be; what could go wrong; how the open trades are doing; what its
  recent calls taught it. Input: price and % changes (15m / 1h / 4h / 24h), ranges, the 4h
  trend, the value area, the last setups, open and recently closed trades, its scorecard and
  its last 6 calls. Gold is skipped while its market is shut (profiles.gold_closed).
- It answers in a fixed JSON schema and makes ONE checkable call: bias up / down / range, a
  target and an invalidation level, a window of 15, 60 or 240 minutes, a confidence and what to
  watch. Levels on the wrong side of the price are marked `bad_levels` at once.
- When the window ends the code grades the call from the 1m candles, no AI: hit (target first,
  or the range held), miss (invalidation first; both in one minute counts as a miss), time
  (neither), no_data (no candles: not counted).
- Learning: the scorecard (hit rate overall, by bias, by confidence, with / against the 4h
  trend, 14 days) and the last calls go into every check-in ("learn" answer), into the daily
  digest (what to change) and into Mattermost /ask. A change of view at medium / high
  confidence is posted (alert `market.checkin`). It never trades on its own calls.
- Cost guard: `AI_CHECKIN_DAILY_LIMIT` (200), `AI_CHECKIN_EFFORT` (low), `AI_CHECKIN_MODEL`
  (claude-sonnet-5-5, the owner's choice for cost; "" = AI_MODEL); a failure pauses that symbol for 10 minutes. Table market_checkins
  (migration 0039). API: GET /checkins (items, scorecards), POST /checkins/{symbol} ("Ask now":
  shared /ask daily limit, audited). Screen: Journal -> Market.

### 4.12 Key levels learned from history (2026-12-18)
`engine/analysis/keylevels.py`: 1h swing highs / lows of the last 60 days (3 bars each side),
clustered within 0.5 ATR. Each later return to a level is scored: held (bounced 1 ATR away within
24 bars) or broke (closed beyond it). A level is strong when it held at least 60% of its tests
with 2+ bounces, or formed from 3+ swings and was never retested. Kept in `key_levels` (migration
0040), rebuilt once a day by the setups agent (checked hourly). Jarvis, the chart watch and the
alerts read them.

### 4.13 Jarvis: the operator agent (phases 1-4 built 2026-12-18)
- Backtest lab (built 2026-12-18, docs/JARVIS.md §10): `backtest_all` / panel 12 tests every
  strategy (bot strategies, idea types, FRVP) on Bybit history or Delta's candles in a
  separate process; fixed-rule verdicts; result posted and spoken. Table jarvis_backtests
  (migration 0046).
- Deploy flow (built 2026-12-18, docs/JARVIS.md §11): `request_code_change` (tier propose)
  drafts; the owner sends it (step-up) as a GitHub issue for Claude Code (.github/workflows/
  claude.yml, owner-only, claude/ branch, never merges); a watcher in the API process opens
  the PR and follows CI; "Merge & deploy" (step-up + DEPLOY) squash-merges the tested commit
  and queues the host deployer once main's CI is green. GitHub token only on the API
  container (JARVIS_GITHUB_TOKEN). Table jarvis_code_changes (migration 0047).
One agent that joins the loop: watches events, thinks with Claude (Sonnet for routine and the owner's questions,
Opus for plans and anything touching live money), acts inside a tier table (read / safe / paper
changes / needs the owner / never), learns patterns with evidence and confidence, and shows
it all on a Jarvis page. No Delta keys, never places orders. Design and build plan:
docs/JARVIS.md.
- Phase 1 (built): container `jarvis` (engine/agents/jarvis). triggers.py (rules, no AI) turns
  ALERTS into thoughts: a losing trade (a paper win is skipped), any live close, a losing
  streak / demotion, danger (kill.auto, liquidation, failed intent), platform problems, big
  moves and critical news; never its own `jarvis.*` alerts. Cooldown per trigger
  (JARVIS_COOLDOWN_MIN 20) and a daily budget (JARVIS_DAILY_USD $3), skipped ones logged.
- engine.py: a thought = a task worked in rounds (Claude + tools, manual loop, prompt caching,
  server-side fallbacks); every round saved (resumes after a restart, 3 attempts at most);
  round cap 12, minutes cap 3, then a final round with tool_choice none ("write it up").
  The owner's questions use the deep model and go first; steer / write it up now / cancel.
- tools.py tiers: read (market, positions, trades, bots, key_levels, journal, reviews,
  health, recall) and safe (remember, pause_strategy, kill_switch with a reason: it
  sets the switch only, never flattens; the owner's kill also stores `flatten_wanted`, which
  Execution polls and retries until flat). After outside text (news) in a task, the acting
  tools (kill_switch, take_trade, remember, request_code_change) are refused for that task.
  No tool can order, go live, raise risk, release the kill switch or read a secret.
- Tables (migration 0041): jarvis_tasks, jarvis_steps (the feed), jarvis_memory. API: GET
  /jarvis, /jarvis/steps?after=, /jarvis/tasks/{id}; POST /jarvis/ask (audited, budget),
  /jarvis/tasks/{id}/steer|finish|cancel. Screen: Jarvis (left rail).
- Big orders: the market data agent records order book walls (big resting orders within
  1.5 % of the price, from its full local book) every 30 s in `book_walls`; big trades come
  from `ticks` grouped per second and side. GET /market/bigflow feeds the chart's Big orders
  layer and Jarvis `big_players` (read only).
- What's happening: GET /market/story?symbol=&minutes= adds up the trend report (15m / 1h /
  4h / 1d), 1h RSI, SMC structure on the chart's timeframe, big trades of the last hour and
  the nearest live walls into a headline, points (each +1 / 0 / -1) and a bottom line, by
  fixed rules (engine/analysis/story.py; no AI, free). The chart's 💡 Explain popup and Jarvis
  `chart_story` (also the free quick answer for "what's happening", in Hindi and Kannada too)
  read it. Ideas only: it places nothing.
- Chart chat: POST /jarvis/ask takes an optional `chart: {symbol, res}` (the floating 💬 Ask
  window on the chart). Free answers use that symbol; the AI prompt says which chart is open
  and asks for BUY / SELL / WAIT with entry, stop, target and reasons. It places nothing.
- Phase 2 (built): engine/jarvis/learn.py. `remember` a pattern with a `check` (strategy,
  symbol, setup, side, UTC hours; expect loses / wins); nightly `update_all` counts closed
  bot_trades since the pattern was saved: confidence = (agree+1)/(samples+2); rule at 0.7 with
  20+ samples, retired under 0.3 with 10+ (migration 0042: check_spec, samples, agree,
  promoted_at, retired_at). `core_text` (rules, facts, patterns, mistakes; 1800 chars) prefixes
  every thought. Schedules: morning plan JARVIS_PLAN_UTC 03:00 and evening report
  JARVIS_REPORT_UTC 18:00 (deep model, once a day by redis flag, skipped if over 3 h late,
  learning runs first); answers
  of schedules, Mattermost questions and thoughts that acted are posted as `jarvis.answer`.
  Mattermost `/jarvis` (status / ask, audited). Read tools news and my_day. Bench:
  engine/jarvis/bench.py (`ta jarvis-bench`), one round per request, first tool scored.
- Phase 3 (built): tiers read / safe / paper / propose (tools.TIERS). Every change goes to
  jarvis_changes with before / after; engine/jarvis/changes.py undoes it only if the values are
  unchanged since, and `adds_risk` makes the API ask for step-up when the undo adds risk.
  propose: jarvis_proposals (risk_limits, plan_off, and the app's own jarvis_live,
  strategy_params, alert_trust), one pending per kind and symbol, 24 h expiry, posted as
  `jarvis.proposal`; approving runs the same route, step-up and audit as the screen. safe:
  `suggest_build` -> jarvis_ideas (the build list; GET /jarvis/ideas has Markdown;
  `ta jarvis-ideas`).
  API: POST /jarvis/changes/{id}/undo, /jarvis/proposals/{id}/approve|reject,
  /jarvis/ideas/{id}. Migration 0043.
- Phase 4 (built): engine/jarvis/desk.py, adapted from claude-trading-skills (MIT): `regime`
  (weights trend .35, drawdown_vol .25, funding .20, momentum .20; needs >= .55 of the weight
  and 2 parts, else UNKNOWN; zones 80 / 40), `circuit` (daily_loss_r of the book, 6R week,
  10R month, 3-loss streak -> 12 h cooldown), `gate` (block > review > pass), `coach`. Read
  tools regime, circuit_breaker, pre_trade_check, coach, playbook (engine/jarvis/playbooks/*.md:
  scenario, second_opinion, postmortem, daily_check). GET /jarvis has `desk`. Voice is the
  browser's Web Speech API only (web/src/voice.ts; nothing server-side): tap the core to
  listen, the final text is asked, the answer read aloud. The core mood adds listening /
  speaking.
- Setup review and chart watch: trigger `bot.open` -> `setup_<symbol>` (deep model when live;
  prompt: pre_trade_check, regime, circuit, levels -> Verdict / Proves it wrong / Watch; live
  NO_GO -> pause or hold). engine/jarvis/watch.py (ChartWatch, called from the agent's cycle
  once a minute, events go to on_event directly, not to ALERTS): chart.move (gold, 15 min,
  JARVIS_GOLD_MOVE_PCT 0.6), chart.level (strong key_levels zone +- JARVIS_LEVEL_PAD_PCT 0.1,
  quiet 6 h per level), chart.regime (hourly, zone stored in redis, UNKNOWN ignored).
  Answers of setup_* / chart_* thoughts are posted as jarvis.answer; btc.move (news agent) is trigger
  chart_move_BTCUSD, its view goes inside the held btc.move message. bot.open carries
  strategy and trade_id.
- Trading by stages (docs/JARVIS.md §8). Stage 1 built: engine/jarvis/book.py, tool
  `take_trade` (tier trade; bot_trades strategy 'jarvis', mode paper via open_paper_trade;
  guards in code: last price, stop 0.1-5 %, >= 1.2R, JARVIS_PAPER_RISK_USD, one open per
  symbol, JARVIS_PAPER_MAX_DAY, desk.circuit(strategy 'jarvis'), product contract value) and
  `my_book` (record.readiness on its R). The paper bot sets r_mult = pnl / risk for strategy
  'jarvis' only. Second opinions: book.save_verdict after each setup_* thought ->
  jarvis_verdicts (migration 0044), scored on close. GET /jarvis has `book`.
- Stages 2-3 (owner's go-ahead 2026-12-18; migration 0045): jarvis_book (mode off / paper /
  live, live_risk_usd, live_max_day); book.propose_ready raises a `jarvis_live` proposal when
  the paper record passes readiness. Only the owner turns it live: PUT /jarvis/book (readiness
  + step-up; more live risk needs step-up; less never) or approving that card. Live trades are
  order intents (origin 'jarvis', actor agent:jarvis) through Risk -> Execution via the
  LiveDesk (engine/jarvis/livedesk.py); Execution stays the only key holder.
  book.sync_live follows them (intent, fills, positions) and grades R; 3 live losses in a row
  or -2R in a day -> back to paper. The global trailing stop trails its live position like
  a live bot trade (its paper trades trail the same way).
- The owner's own positions (docs/JARVIS.md §9): position.opened -> position_<SYM> thought
  (only when watch.held_by_bot is false); the chart watch's position.nostop / near_stop /
  near_target -> pos_* thoughts; answers posted and served by GET /jarvis/heads-up, read
  aloud by the app's heads-up card. JARVIS_POSITIONS.
- Neural view (web/src/components/JarvisNeural.tsx, helpers senseOf / routeOf / toolHeat in
  web/src/jarvis.ts): an SVG network (senses -> 2 neuron layers -> core -> tools / outputs);
  each step from /jarvis/steps is a pulse along its route (RAF loop, refs, no re-render per
  frame); landscape and portrait layouts; prefers-reduced-motion = no pulses.

## 5. Data

- **Live**: Market Data agent records ticks, order book snapshots and candles 24/7 into TimescaleDB.
- **Historical (free)**: `scripts/backfill_candles.py` — pull Delta REST historical OHLC candles (confirm endpoint/limits in docs) for chosen symbols/resolutions; idempotent, resumable.
- **Historical (paid, tick-level)**: optional Tardis.dev `delta-india` feed (same message format as live WS) → loader in `/backtest`. Only since 2026-10-29; `server.sh tardis-check` compares it with Delta first.
- **Historical (free, years, proxy)**: Bybit's public trade archive (public.bybit.com/trading;
  BTCUSDT since 2020-03-25, XAUTUSDT since 2025-04-03) → 1m candles as `BYBIT:<Delta symbol>`,
  source `bybit` (`engine/scripts/bybit_history.py`, `server.sh bybit-load`). Never mixed with
  Delta's candles; used only by backtests (Strategies page price "bybit", up to 3 years; CLI
  `--symbol BYBIT:BTCUSD`). `bybit-check` must say CLOSE against Delta's production 1m candles
  (median close difference past the average gap ≤ 0.05%, 15m return correlation ≥ 0.98, 15m
  direction ≥ 93%) before results are trusted. Binance Vision was rejected (its licence forbids
  live-trading use); Dukascopy now needs requester-pays AWS. Bybit's API terms forbid
  commercial exploitation: personal backtests only, data stays on the server, `bybit-forget`
  deletes it.
- Core tables: `products, candles, ticks, orderbook_snapshots, signals, order_intents, orders, order_events, fills, positions, closed_positions, funding_payments, wallet_snapshots, strategies, risk_limits, audit_log, users, sessions, devices`.
- Hypertables for ticks/candles; retention + compression policies.

---

## 6. Control API (FastAPI)

- Auth: passkeys (WebAuthn) primary, TOTP fallback; short sessions (1 h idle, 12 h at most; owner, 2026-12-27; was 15 min); refresh tokens in httpOnly secure cookies, rotated on use. A rotated token used again ends the login, unless the newer login was never used: then its answer was lost (a phone that slept) and the device may try again (2026-12-28).
- **AI analyst** (owner's request, 2026-12-14): Mattermost `/ask` sends a read-only snapshot
  to the Claude API and posts the answer. No tools, no order path: the LLM can only produce
  text; the key is in the API container only. No LLM ever sits between a signal and an order.
- **Step-up re-auth** for: going live, raising limits, changing strategy state, orders above a configurable size, leverage changes, cancelling the stop-loss of an open position (moving it does not). **Kill switch never requires step-up.**
- *Order safety nets (2026-12-20, code review):* Execution checks the bus with its own ping (the local dead-man fires only when Redis is really unreachable); an approved order that opens or adds risk expires 60 s after approval if not yet sent; the kill switch stores `flatten_wanted`, which Execution polls (10 s, and at startup) and retries until flat; Risk refuses new risk when the newest wallet snapshot is older than 2 min (`account_data_fresh`); a refused close from the strategy runner is re-sent 3 times, then the critical alert `close.failed` (engine/common/trading/closes.py). Closes, cancels and stop moves are never held back by any of these.
- Endpoints (all audited):
  - `GET /positions`, `GET /orders/open`, `GET /orders/history`, `GET /fills`, `GET /positions/closed`, `GET /pnl?period=`
  - `POST /orders` (place), `PATCH /orders/{id}` (modify), `DELETE /orders/{id}`, `DELETE /orders?symbol=` (cancel all)
  - `POST /positions/{symbol}/close` (full or %), `POST /positions/close-all`
  - `POST /leverage`, `GET/PUT /risk-limits`, `GET/PUT /strategies/{name}/state`
  - `POST /kill-switch`, `POST /backtests`, `GET /backtests/{id}`
  - `GET /export/trades.csv`
  - `WS /stream` — live positions, orders, fills, PnL, agent health
- Manual orders → create `order_intent(origin=manual)` → Risk → Execution. API never talks to Delta order endpoints directly.
- Idempotency key on all mutating requests; per-user rate limit on order actions (e.g. 10/min).
- *Implementation notes (Phase 4):* "all audited" means every change, every login/logout/step-up/passkey event and every CSV export is written to the append-only `audit_log` (actor `user:<name>`); plain reads are not (they would flood the log). Users are created only from the server shell (`python -m api.admin add-user`), never over HTTP. Sessions: opaque tokens stored as SHA-256 hashes; `sid` (15 min idle, 12 h max), `rt` refresh cookie scoped to `/auth/refresh` and rotated on use (a reused old refresh token revokes the session); all cookies httpOnly, Secure, SameSite=Strict. CSRF: every change needs an `Origin` equal to `API_ORIGIN` plus an `Idempotency-Key` header. Step-up lasts 5 min; a fresh login counts as one. TOTP codes are single-use; 5 failed logins per user or IP lock for 15 min. A login from a new device raises a critical alert. Manual order intents use idempotency key `api:<user id>:<Idempotency-Key>`. `POST /backtests` returns 501 until Phase 6. Extra endpoints: `/auth/*`, `/push/*` (Web Push subscriptions, test alert), `GET /intents`, `GET /audit`, `GET /health/agents`, `GET /kill-switch`, and a minimal `/ui` page until the PWA (Phase 5; removed 2026-12-26, `/ui` opens the app).
- *Implementation notes (TradingView webhooks, added in Phase 5 at the owner's request):* `POST /inbound/tradingview/{id}` turns a TradingView alert (JSON: secret, symbol, action buy/sell/close/cancel, size in Delta contracts, optional type/price/reduce_only/stop_loss/take_profit/percent/id) into an order intent with origin `webhook:<name>`, which goes Risk → Execution like any other; it only queues the intent and answers 202 (TradingView cancels after 3 s). TradingView cannot log in, send headers or sign requests, so a webhook is guarded by: TradingView's four source IPs (Cloudflare Access bypass limited to those IPs for that one path, and `WEBHOOK_ALLOWED_IPS` in the API), an unguessable id in the URL, a secret in the message (SHA-256 stored, compared in constant time), a symbol allowlist and max size per order fixed at creation, `WEBHOOK_RATE_PER_MIN` (10), dedupe on the message `id` (else on the exact message within a minute), a 4 KB body limit and unknown fields refused. Webhook orders cannot answer step-up, so creating a webhook, enabling it, widening it and rotating its secret all need step-up instead; disabling and deleting never do. Every delivery is logged (`webhook_deliveries`, secret redacted), accepted orders are audited as `webhook:<name>`, and refused deliveries from a known webhook raise an important alert. Management: `GET/POST /webhooks`, `PATCH/DELETE /webhooks/{id}`, `POST /webhooks/{id}/rotate`, `GET /webhooks/{id}/deliveries`; UI in Settings → TradingView webhooks. Owner guide: `docs/tradingview-webhooks.md`.

---

## 7. Web + phone UI (React PWA)

- **Dashboard**: equity, today's PnL, open positions, agent health cards, big kill switch.
- **Trade ticket**: market/limit/stop/bracket, post-only, reduce-only, TIF, leverage; shows est. margin, liquidation price, fees before confirm; two-step confirm above threshold.
- **Positions**: live PnL, entry, mark, liq. price, margin, origin; close 25/50/75/100%.
- **Open orders**: modify price/size/TP/SL, cancel, cancel all.
- **History**: orders (filled/cancelled/rejected + reason), fills (fees, slippage), closed positions (realized PnL, funding, duration); filters by symbol/date/strategy/origin; CSV export.
- **Journal**: one card per trade (first fill that opens a position to the fill that makes it flat), derived from fills, orders, intents, webhook deliveries, strategy events and 1m candles: what opened it (manual / TradingView alert / strategy / outside the app), entry fill vs the mark at the request, best and worst price while open, what closed it (stop-loss / take-profit / alert / manual / kill switch / liquidation), gross and net PnL (fees estimated from product rates), ROE at the leverage then, R when a stop was set, and factual observations. The owner adds a note, tags and a 1–5 rating (`journal_notes`, audited; no step-up: it changes no trading state). API: `GET /journal`, `PUT /journal/{key}/note`.
- **Charts**: TradingView Lightweight Charts with entry/exit markers and order lines (drag-to-modify in a later phase).
- **Strategies**: lifecycle board, per-strategy PnL, start/pause, backtest runner + report (equity curve, drawdown, trade list, metrics).
- **Risk**: view/edit limits (step-up auth). *Order size tiers* (owner's request, 2026-12-13): 500 to 5,000 contracts in
  steps of 500, each with its own core limits (order size and notional, position notional,
  total exposure, leverage, daily loss, open orders, liquidation distance, price band, mark
  age, orders per minute); unedited tiers are derived from the size at the BTCUSD price.
  Applying one writes its values into the global limits (and caps correlated groups at its
  exposure); Risk enforces them as before; the same rule applies: raising needs step-up,
  lowering does not. Per-symbol overrides still win. Audited, alert to Mattermost. *Equity-based limits* (owner's request, 2026-12-13): optional `equity_notional_multiple` (M) and
  `daily_loss_pct` (D) replace the fixed dollar limits with M x live equity (position 1.2 M,
  exposure and correlated groups 1.5 M) and D % of the day-start equity; unknown equity fails
  closed; switching on / raising / switching off needs step-up.
- **Audit log** view. **Settings**: devices, passkeys, alert preferences, TradingView webhooks.
- PWA: installable, Web Push (iOS 16.4+ when added to home screen), biometric/passkey unlock, tokens never in localStorage, lock-screen notifications show summaries only. One opt-in exception per phone (Settings > Alerts, migration 0057): the P&L line (`engine/agents/alerts/pnlticker.py`): off by default; "profit / loss only" shows ▲ / ▼ per position, no amounts; "with amounts" shows open P&L per position and today's change. One silent notification (tag `pnl`), taken away and put up anew every minute while positions are open (some phones drop it from the lock screen at every unlock; only a new one returns) (TTL 2 min, high urgency: a locked idle phone may hold back less until it expires), one with sound within seconds of choosing it or "Send it now"; the last send or its error is shown there (migration 0088), one "Flat" when the last closes. The text is each symbol's P&L after fees (`engine/common/trading/livepnl.py`: mark price, taker fee in and out, GST). Jarvis reads it (`lock_screen_pnl`); only the owner changes it. A web notification can't be live or coloured, so a small Android app (`android/`, docs/phone-app.md) shows the same second by second: feed `GET /inbound/phone/pnl` (api/routes/phones.py), one key per phone (hash kept, migration 0089), pairing with step-up, read-only, wrong keys limited per IP, removed phones cut off within seconds. `/inbound/phone` needs a Cloudflare Access bypass; nothing else is reachable with the key.
- Phase 2 option: Expo (React Native) app reusing the typed API client.
- *Implementation notes (Phase 5):* **Vite + React + TypeScript SPA instead of Next.js.** The build is plain static files that the Control API serves at `/app/` on its own origin, so: (1) the strict CSP (`script-src 'self'`, no inline scripts) holds; Next.js needs inline bootstrap scripts or per-request nonces; (2) the SameSite=Strict httpOnly cookies and the Origin + Idempotency-Key CSRF checks work unchanged, with no CORS and no second origin to protect behind Cloudflare Access; (3) no Node server runs in production (one fewer service to patch; Node is only a Docker build stage). Server rendering buys nothing for a single-user, logged-in app. API additions for the UI: `GET /app-config`, `GET /market/products`, `GET /market/quote/{symbol}`, `GET /market/candles`, `POST /orders/preview` (notional, margin, fee, approximate liquidation price, step-up needed and a Risk dry-run; creates nothing), `GET /alerts`, passkey delete, device/session list and revoke, and mark-price (≤1/s/symbol) and subscribed-candle events on `WS /stream`. REST stays the source of truth; stream events only trigger refetches. A step-up prompt answers `403 step_up_required` and retries the same request with the same Idempotency-Key. The app locks after the idle timeout and unlocks with a real server step-up (passkey or TOTP). Fees on fills are **estimates** from the product's maker/taker rate (the `v2/user_trades` fill feed we store has no commission field; order history shows `paid_commission` where Delta gives it); slippage is vs the mark price when the order was created; funding per closed position is not tracked yet (shown as —). Liquidation price is an isolated-margin approximation. Chart timeframes 1m–1d: those not stored are built from a stored resolution and aligned to midnight UTC as TradingView does. The owner's TradingView indicator (Bayesian trend + order-block TP) is ported to `web/src/indicator/` and drawn on the chart, its inputs editable and saved as strategy `vj_bayes_ob` (view only until it becomes a Phase 6 strategy; then setting changes need step-up). Charts use Lightweight Charts with its logo off (the logo injects an inline style the CSP blocks and sends the hostname to TradingView) and a visible "Charts by TradingView" credit instead. The service worker handles push only (no offline cache of account data) and shows title + severity only.

---

## 8. Security (non-negotiable)

**Exchange keys**
- Trade permission only, **withdrawals never enabled**.
- IP-whitelist keys to the EC2 Elastic IP (must be an Indian IP: Delta India rejects non-Indian whitelist entries, hence Mumbai).
- Separate keys: read-only (data, reconciliation, API) vs trade (Execution only).
- Rotate every 60–90 days; runbook in `/docs`.
- Delta account: 2FA + anti-phishing on.

**Secrets**
- AWS Secrets Manager + customer-managed KMS key; fetched at startup via EC2 IAM role (no AWS keys on disk).
- `gitleaks` pre-commit + CI. `scripts/guard.py` (a Claude Code hook, `.claude/settings.json`) refuses Claude's own `git commit` / `git push` when a change holds a key, a secrets file or withdrawal code. Log formatter masks keys/signatures/tokens.

**Server & network**
- **Zero inbound ports.** Shell via AWS SSM Session Manager; API exposed only via Cloudflare Tunnel.
- Cloudflare Access (identity allowlist) in front of web + API. One exception: `/inbound/tradingview` bypasses Access **only for TradingView's four source IPs** (TradingView cannot authenticate to Access); the API checks the IP again plus a per-webhook secret and limits (§6 notes).
- Private subnet; Redis and Postgres not exposed, password + TLS.
- Egress restricted where feasible (Delta, Mattermost server, ntfy server, AWS endpoints).
- Hardened OS, unattended security upgrades; containers non-root, read-only FS, dropped capabilities.

**App**
- Passkeys/TOTP, step-up auth, short sessions, strict CORS/CSP/security headers, rate limits, idempotency keys, immutable audit log (device, IP, action, before/after).

**Supply chain**
- Pinned deps with hashes; Dependabot; `pip-audit`, `npm audit`; Trivy (images); Semgrep/CodeQL; branch protection; deploy only via CI.

**Data**
- Encryption at rest (KMS) and in transit; S3 backups with versioning + Object Lock; nightly DB snapshot.

**Monitoring**
- CloudTrail, GuardDuty, audit log, anomaly alerts (unusual order rate, new-device login, unexpected positions).
- Incident runbook: kill switch → revoke Delta keys → rotate secrets → snapshot instance for forensics.

---

- **Timeframes** (the owner, 2026-12-30): 7m is the default for entries, on paper, live, the chart and in alerts; 3m is
  used nowhere (not offered on the chart, on the Strategies page or to Jarvis; migration 0090). The pullback alerts read the
  7m EMA 20 with a 15m filter. Trades booked on a low timeframe show on every higher one (web/src/indicator/trades.ts).
- **Pullback bot** (2026-12-13, removed 2026-12-26 with the other stopped bots, §4.9): it could
  take the READY setup cards by itself. The cards stay, for the owner's own orders (their settings
  are on Bot -> Strategies). `/bot` and the Bot page keep the status, the reports and the **risk
  per paper trade** (default $5, never more than 1% of the equity): lowering is at once, raising
  asks for the code. `Bot.manage` (engine/agents/setups/bot.py) still runs every open paper trade
  and follows any live trade the old bot left to its close.
- **Entry guards for every automated entry** (Jarvis build list, 2026-12-19; bot, strategy
  runner, idea paper trades; paper and live; `engine/common/trading/entryguard.py`):
  news blackout; circuit breaker (live only); **side cooldown**: 3 losing trades on one side
  of a symbol within 6 h (any strategy) and that side waits 4 h after the last; **reversal
  lock**: after a 30m trend-reversal alert the other side waits until a 1h candle closes
  back beyond the reversal's stop, or 24 h; **bounce filter** (shorts): in a 4h downtrend
  (EMA 50/200), price over 1.5 ATR(1h) above the last day's 15m swing low with rising 15m
  lows holds new shorts until a 15m lower high; mirrored in a 4h uptrend (a drop over 1.5
  ATR(1h) from the 15m swing high with falling 15m highs holds new longs until a 15m higher
  low). Every block
  is logged with its plan (`entry_blocks`, migration 0050) and scored on the candles by the
  setups agent every 10 min (stop first = loss saved, target first = winner missed; 3 days
  without either = none); Jarvis's `guard_stats` tool reports it. **Lab verdict**: a
  strategy that the latest backtest run of the
  last 30 days judged losing in both halves opens nothing new on that symbol, paper or live,
  until a later run says otherwise (`lab_guard`).
- **Entry tags** (2026-12-26, `engine/analysis/entrytags.py`, `bot_trades.tags`, migration 0075): the
  setups agent tags every filled trade (against the 4h trend, far from a 30m zone, no room, tight
  stop) from candles known at the entry; `GET /bot/entry-tags`. They measure, they never block.
- **Sizing by risk, capped at 1 % of equity** (2026-12-19): bot, idea paper trades and
  strategies size from the stop with the risk per trade capped at 1 % of the latest wallet
  equity; PAPER_CONTRACTS is only a cap on a paper trade's size now. Every bot close stores
  its R (risk > 0), so the circuit breaker and reviews see every trade (0049 backfills).
- **Idea stops and confluence location** (2026-12-19): retest and confluence stops sit
  beyond the zone's far side plus 0.2 ATR(30m); a confluence idea needs the price inside a
  supply / demand zone (a value-area edge alone is not enough). Near misses (filtered) are
  alerted but not paper-traded. Idea paper trades (and the lab) move the stop to the entry
  at +0.8R.
- **Paper never trades on a live server** (2026-12-13): with `DELTA_ENV=production` the
  strategy runner's Paper state simulates trades in the bot ledger instead of sending orders.
- **Position guard** (2026-12-12): every open position, however it was opened (also by hand
  on Delta), must have a stop-loss and take-profit. The reconciliation agent adds a Delta
  position bracket after a 30 s grace period through Risk -> Execution (origin `guard`) and
  alerts; switching the guard off on the Risk page needs step-up. Owner's choice
  (2026-12-20): `leave_external_positions` (off by default, ON needs step-up) leaves out
  positions whose newest entry order did not come from this app (origin `external`): no
  guard bracket, no trailing / part profit from the global switches; the kill switch and the
  daily loss limit still cover them.
- **Orders from Mattermost** (owner's choice, 2026-12-12): only via an `/entry` setup's
  HMAC-signed Place order button (key random, in Redis) followed by the authenticator code
  of `MATTERMOST_TRADER` (single-use, 5 wrong codes lock for 10 min). The order is an intent
  (origin `mattermost`, one per setup id) that goes Risk -> Execution with the setup's bracket
  SL / TP; size is the Risk page's Default order size (0 = off; raising it needs step-up).
  Closing a position from Mattermost needs no code (it only reduces risk). `/deploy` queues
  a deploy with the same authenticator code and the same rules as the app. Everything is
  audited. Mattermost has its own login + MFA; the integration URLs are internal-only (and
  behind Cloudflare Access from outside).

## 9. Hosting

| Component | Where |
|---|---|
| Engine (all agents, Redis, Postgres) | **Indian VPS** (Ubuntu 24.04, KVM, static Indian IP whitelisted on the Delta keys), Docker Compose, provisioned by `infra/vps/provision.sh` (changed from AWS EC2 Mumbai; live since 2026-12-12) |
| Secrets | `.env` on the server, `chmod 600`, owned by the `tradearena` user (no AWS Secrets Manager) |
| Backups | restic, encrypted, off-site (B2/S3), nightly timer (`infra/vps/backup.sh`) |
| Control API exposure | Cloudflare Tunnel + Cloudflare Access (until then an SSH tunnel) |
| Web/PWA | Served by the Control API on the same origin, behind the same Cloudflare Tunnel + Access (Phase 5) |
| Metrics/dashboards | Self-hosted Prometheus + Grafana (compose profile `monitoring`): `engine/agents/metrics` exports agent heartbeats and trading state, plus node / Postgres / Redis exporters; Prometheus rules alert through the ALERTS stream; Grafana on 127.0.0.1:3000 (SSH tunnel, later Cloudflare Access) |
| Uptime heartbeat | Healthchecks.io |

**Why Mumbai, not Tokyo:** Delta India API key IP whitelists only accept Indian IP addresses, so a Tokyo Elastic IP cannot be whitelisted. Mumbai adds roughly 70–120 ms per round trip to the Tokyo matching engine (estimate; measure in Phase 7). Acceptable for candle-based strategies on minute+ timeframes; not suitable for latency-sensitive market making. Revisit only if Delta changes the whitelist rule.

---

## 10. Strategy development & testing pipeline

1. **Research** — notebooks + vectorbt; fast parameter sweeps to kill bad ideas early.
2. **Event-driven backtest** — real `Strategy` class replayed through `/backtest` simulator with maker/taker fees, slippage model, funding payments, latency. Output report via QuantStats.
3. **Robustness** — walk-forward, untouched out-of-sample, parameter sensitivity, Monte Carlo trade reshuffle, regime splits (trend / range / crash).
4. **Paper on testnet** — 2–4 weeks; compare live vs backtest for same period.
5. **Live small** — minimum size, 2–4 weeks, tight risk limits.
6. **Scale** — only while live tracks backtest within tolerance.

**Promotion gates (set before testing, edit in config)**: Sharpe > 1.5 after costs, max drawdown < X%, ≥ 100 trades, profit factor > 1.3, live vs backtest PnL within tolerance. Failing any gate → back to research.

Tools: vectorbt, own simulator, Optuna (with walk-forward only), QuantStats.

**Idea alerts are measured the same way (2026-12):** every type of idea alert that carries an
entry and a stop (near misses, trend reversals, retests, false breaks, confluence 6/8+ and its
STRONG tier) is paper-traded as its own strategy (`missed_*`, `confluence*`, migration 0032;
entry the alert's close, its stop, 2R target, closed by the bot on 1m candles with fees). The
leaderboard, reports and `/ask paper` (paper dollars at one fixed size per symbol: the
`bot_trades_shown` view, migration 0080; decisions read `bot_trades`) judge each type like any strategy (too early under 20
trades). A type is only considered for orders after a profitable paper record, then
`live_small` by the owner with step-up, through Risk -> Execution; the paper-trading code itself
never sends orders.

**FRVP POC retest (2026-12-17):** the chart's automatic FRVP 1 (volume profile of the last big
swing) is computed on the server too (`engine/analysis/frvp.py`). With the 4h trend, a 7m
candle that pulls back to its POC from the trend's side and rejects it (trend colour, closed in
its outer 40 %, back beyond the POC) is an idea: `signal.frvp`, an amber "POC BUY / SELL"
marker, its own row in the Ideas tab and the paper strategy `frvp_poc` (migration 0034; stop
just beyond the POC or the candle, 0.3-1.5 %, 2R; one per side per 2 h). The FRVP POC also
counts as a confluence location. `bash scripts/server.sh frvp-backtest [days]` backtests it on
the server's real candles (BTC, ETH; 2R, 2R + breakeven, 3R, 1.5R; both halves shown). It is
judged by those numbers and its paper record before anything else.

---

## 11. CI/CD

- `ci.yml`: ruff + mypy, shellcheck, pytest (unit + integration against real Postgres and
  Redis; testnet tests behind a flag), pip-audit; eslint + tsc + vitest, npm audit, Playwright
  e2e (desktop, Android, iPhone viewports) against the real API and agents with a fake
  exchange; the engine image build; gitleaks. Not yet: Trivy, Semgrep. The slow parts run
  side by side (2026-12-23): pytest in two jobs (engine/tests, api/tests), e2e in two (desktop,
  the phones), lint and unit tests apart; every job has a time limit (a stuck one fails, it
  does not run for hours); Chromium's system libraries come with the runner image and are
  installed only when the browser does not start (`--with-deps` every run once spent 13 min
  fetching fonts from a slow apt mirror). About 4 minutes end to end.
- Deploys are pull-based, no inbound ports: the app's **Settings → Deployments** (step-up +
  typing DEPLOY; optional "deploy when flat"; roll back) inserts a row into `deploy_requests`;
  a systemd timer on the VPS (`engine/scripts/deployer.py`, as `tradearena`, read-only deploy
  key, optional read-only GitHub token for CI state) fetches `origin/main`, reports to
  `deploy_state`, fast-forwards, rebuilds with Docker Compose, waits for the API and every
  agent to be healthy, and resets + rebuilds the previous commit on failure. The API never
  gets Docker or git. `bash scripts/server.sh update` remains the manual path.
- Environments: `local` (docker compose, testnet), `staging` (testnet), `prod`.

---

## 12. Phases & acceptance criteria

**Phase 1 — Foundations (testnet)**
- Monorepo, docker-compose (Redis, Postgres+Timescale), config/secrets loader, logging with masking, Delta client wrapper (signed requests, weighted rate limiter), product cache.
- ✅ Can fetch products, tickers, wallet on testnet; unit tests pass; gitleaks clean.

**Phase 2 — Market data**
- Market Data agent (public + private WS, heartbeat, reconnect + snapshot resync), candle backfill script, Timescale storage.
- ✅ Runs 24h without gaps; kill WS manually → recovers and resyncs; candles match REST. *(Owner decision 2026-12-12: 6 h on the Mac, kept awake, is enough to sign off Phase 2; the full 24 h check is repeated on the live server during its dress rehearsal.)*

**Phase 3 — Risk + Execution + Reconciliation**
- Order intents, Risk agent with limits + kill switch, Execution agent (all order types, modify, cancel, close, idempotency, dead-man switch), Reconciliation agent.
- ✅ Place/modify/cancel/close on testnet via a CLI; double-submit test sends one order; over-limit orders rejected with reason; dead-man switch cancels orders when connection is cut.

**Phase 4 — Control API + Alerts**
- FastAPI with auth (passkey/TOTP), step-up, all endpoints in Section 6, WS stream, audit log; Alert agent (Mattermost, Web Push, ntfy) + Healthchecks heartbeat; Cloudflare Tunnel + Access.
- ✅ Full manual trading via API on testnet; every action audited; alerts arrive on phone by severity; no open inbound ports.

**Phase 5 — Web + phone UI**
- React PWA (Vite; see §7 notes): dashboard, trade ticket, positions, orders, history, CSV export, charts, risk, audit, settings, push.
- ✅ Everything in Section 7 works on desktop browser and installed on Android + iPhone.

**Phase 6 — Strategies & backtesting**
- Strategy interface, strategy runner, allocator, one sample strategy, event-driven simulator, backtest runner in UI, lifecycle board.
- ✅ Sample strategy: backtest report → paper on testnet → live-vs-backtest comparison shown in UI.

**Phase 7 — Production hardening & go-live**
- Terraform/EC2 Mumbai (ap-south-1), Secrets Manager, KMS, S3 backups, CloudTrail, GuardDuty, runbooks, security review, load/failure tests (restart mid-order, WS drop, API errors, rate-limit bursts).
- ✅ Security checklist (Section 8) all ticked; prod keys IP-whitelisted, no withdrawal permission; live at minimum size.

**Phase 8 — Later**
- More strategies, drag-to-modify chart orders, Expo native app, LLM analyst agent, Tardis tick data, multi-user roles.

---

## 13. Disclaimer

This is an engineering plan, not financial advice. Leveraged crypto derivatives can lose more than expected through liquidation and funding costs. Verify tax and regulatory rules that apply to you in India before trading.

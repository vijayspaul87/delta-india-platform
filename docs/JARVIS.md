# Jarvis: the platform's operator (design, 2026-12-18)

Status: **phases 1-4 built** (2026-12-18; PLAN.md §4.13). Phase 4: the trading desk (claude-trading-skills, MIT), voice and the new core. Owner asked: "build jarvis around this, which works autonomously
for this app ... efficient, learns things and executes ... a cool page that shows what's
happening behind the scenes", with FatihMakes/Mark-LVIII as the reference.

## 1. What we take from Mark LVIII, and what we don't

Mark LVIII is a desktop voice assistant: a Gemini Live voice session, ~30 tools ("actions")
plus drop-in plugins, a background task engine, a long-term memory, a "proactive" engine that
speaks up on its own, and a sci-fi HUD (Arc Core centrepiece, panels wired to it, activity
log). Its licence is **CC BY-NC 4.0** (no commercial use), so we copy **no code or art**,
only ideas, re-built for our stack (Python agents, Redis, Postgres, React PWA, Claude API).

| Mark LVIII idea | Keep? | Our version |
|---|---|---|
| Tools with a fixed contract (short result, never raise, return fast) | Yes | Jarvis tools = thin wrappers over our existing APIs/modules, each with a risk tier |
| Task engine: rounds, checkpoint every round, time and round budgets, `steer`, "write it up now" | Yes | `jarvis_tasks` + `jarvis_steps` in Postgres; a task resumes after a restart |
| Agents as markdown files (`agents/researcher.md`: tools, minutes, rounds) | Yes | `engine/jarvis/agents/*.md`: market-watcher, trade-coach, researcher, ops |
| Memory: small core always in the prompt, the rest recalled on demand; store only facts | Yes | `jarvis_memory` facts with evidence and a confidence that rises or falls with results |
| Proactive engine: decides *when* to speak, rotates focus, cooldowns | Yes | Event triggers (trade closed, trend flip, kill switch, loss streak) + a daily plan, not a timer |
| "The right tool, measured": a bench of real requests | Yes | `engine/tests/jarvis_bench`: requests -> expected tool; run before changing prompts |
| HUD: one living screen, core in the middle, numbered panels, activity log | Yes | The Jarvis page (section 6), in our dark theme, our own design |
| Voice in and out (Gemini Live, Whisper, ElevenLabs) | Later | Text first (app, Mattermost `/jarvis`); browser speech-to-text as an option later |
| Control of the computer (windows, apps, browser, files, face lock) | No | Not needed on a server; a large attack surface |

## 2. The job

The platform's loop is run -> analyse -> get better -> build -> run. Today each step is a
separate agent (the bots, reviewer, market journal, nightly review) and the owner joins the
dots. **Jarvis joins them**: it watches everything, decides what needs doing, does what it is
allowed to, asks for what it is not, and remembers what worked.

Every day, unprompted:
1. **Morning plan (08:30 IST)**: trend, key levels and news for BTC and gold; how the books
   did; what it will watch today; anything that needs the owner.
2. **Watch**: wakes on events, not on a clock (section 4).
3. **Act** inside its limits: pause a book on a bad streak, run a backtest or replay to check
   a hunch, ask the analyst a follow-up, tune paper settings by the evidence rules.
4. **Learn**: every claim it makes ("pullbacks in gold fail before London open") becomes a
   memory with evidence; later results raise or lower its confidence, and wrong ones die.
5. **Evening report (23:30 IST)**: what happened, what it did and why, what it learned,
   what it proposes to build next (fed to the next Claude Code session).

## 3. What it may do (the safety line)

Jarvis is an orchestrator, **not a trader**. It holds no Delta keys and never calls order
endpoints; the existing rules stand (only Execution holds the trade key, every order goes
Risk -> Execution, never withdrawals, testnet until Phase 6).

| Tier | Examples | How |
|---|---|---|
| **Read** | prices, positions, journal, reviews, levels, scorecards, logs, health | free |
| **Safe** (reduces risk or only computes) | backtest, history replay, ask the analyst, write a note, **pause a book or a strategy, put live back to paper, kill switch, make your guards stricter, trail stop / part profit ON for your position** | does it, then tells you (undo button) |
| **Paper changes** | undo a change of the paper tuner, test one idea on paper | does it, logged, undo button |
| **Needs you** | go live, more risk on a live book, any live setting, a looser guard, trail / part profit OFF, deploy | proposal card -> your tap + step-up code |
| **Never** | place / modify orders itself, withdrawals, loosen a Risk limit, read secrets | no tool exists |

Two guards on the safe tier: its kill switch only *sets* the switch (new risk blocked; open
positions and stops untouched; flatten is the owner's button), and once a task has read
outside text (the `news` tool or a news trigger) the acting tools (`kill_switch`,
`take_trade`, `remember`, `request_code_change`) are refused for the rest of that task.

## 4. How it runs efficiently

- **One container** `jarvis` (`engine/agents/jarvis`), no Delta keys, only ANTHROPIC_API_KEY and/or CLAUDE_CODE_OAUTH_TOKEN (the Claude plan: each thought runs as `claude -p` with Jarvis's tools served by engine/jarvis/mcpserver.py; PLAN.md §4.10).
- **Event-driven.** A rules layer (no AI) reads the ALERTS stream and the DB and decides if
  something is worth a thought: trade opened/closed, trend flip, loss streak, kill switch,
  big move (> 2 ATR in 15 m), market journal miss streak, agent down, failed order. Most
  minutes cost nothing. Quiet hours and a cooldown per trigger type stop chatter.
- **A thought = a task** with a time and round budget, run by the task engine: Claude with
  tool use (manual loop, so every tool call is checked against the tier table and logged
  before it runs). Each round is saved, so a restart resumes.
- **Models by job**: Sonnet 5.5 for event thoughts and routine checks (effort low); Opus 5.5
  for the morning plan, the evening report and anything touching live money (effort medium).
  The owner's questions (app and Mattermost) go to `JARVIS_ASK_MODEL`, Sonnet 5.5 by default
  (about half Opus's price); set it empty to answer them on `JARVIS_DEEP_MODEL` again.
  Prompt caching on the fixed system prompt + tool list (same order every call).
- **Budgets**: `JARVIS_DAILY_USD` (default $3), per-task round cap (12) and minutes cap (3);
  over budget it falls back to rules-only and says so on the page.
- **No duplicate work**: it reads the reviewer's reviews and the market journal instead of
  re-asking; it asks the analyst only for what is missing.

## 5. How it learns

- `jarvis_memory(kind, text, evidence, confidence, uses, wins, losses, last_checked)`;
  kinds: `fact` (owner said), `pattern` (seen in data), `rule` (proven, used in decisions),
  `mistake` (it was wrong; why).
- A `pattern` needs a check: Jarvis states how to verify it (a replay, a query); the nightly
  job runs the checks. Confidence rises with confirmations, falls with misses; at 0.7 with
  20+ samples it becomes a `rule`, under 0.3 it is retired. Rules feed proposals ("turn the
  gold pullback off before 12:00 UTC"), still applied only through the evidence gates.
- The prompt carries only the core: the owner's facts and the top rules (about 1,500
  tokens); the rest is recalled with a `recall` tool by symbol/setup/tag.
- **Bench**: 50 real owner requests -> expected tool/answer shape, run in CI with a fake
  model and nightly against the real one; a prompt change that lowers the score is refused.

## 6. The page: Jarvis (new left-rail item)

One living screen, our own look (dark, cyan accent), works on the phone.

```
+--------------------------------------------------------------------------------+
| JARVIS  ● watching   today: 14 thoughts · $0.41 of $3 · next: evening report   |
+----------------------+-----------------------------------+---------------------+
| 01 MARKET            |                                   | 04 NEEDS YOU        |
| BTC ▲ up  50,210     |          .-~~~~~~~-.              | [Go live BTC?]      |
| GOLD ▼ down 2,641    |        /  rings turn \            |  evidence · Approve |
| key levels, journal  |       |   CORE pulse  |           +---------------------+
+----------------------+        \  state text /            | 05 MEMORY           |
| 02 BOOKS             |          `-~~~~~~~-'              | rules 6 · patterns  |
| BTC paper +2.8R      |   lines pulse from each agent     | 14 · retired 3      |
| GOLD paper +0.4R     |   to the core when it reports     | newest: "..."       |
+----------------------+-----------------------------------+---------------------+
| 03 AGENTS  market ● risk ● exec ● setups ● reviewer ● news ●                 |
+--------------------------------------------------------------------------------+
| 06 BEHIND THE SCENES (live)                                                     |
| 14:02 trigger  trade closed BTC -1R (stop)                                      |
| 14:02 think    "third stop-out in a pullback at 2nd test of a level" (Sonnet)  |
| 14:02 tool     history_replay(BTCUSD, pullback, tests>=2) -> 31 trades -0.2R    |
| 14:03 act      paused setup 'pullback' on BTC paper (safe tier)  [undo]         |
| 14:03 learn    pattern: "2nd-test pullbacks lose" conf 0.55 (needs 20 samples) |
+--------------------------------------------------------------------------------+
| > ask Jarvis ...                                   [steer] [write it up now]   |
+--------------------------------------------------------------------------------+
```

- **Core**: animated rings (CSS/SVG, `prefers-reduced-motion` respected); colour = state
  (cyan watching, amber thinking, green acting, red needs you); the state text is the current
  thought.
- **Behind the scenes**: the live step stream (SSE on the existing `/stream`), each step
  expandable to its input, the tool result and cost; filter by trigger / thought / action.
- **Needs you**: proposals with evidence and Approve / Reject (step-up when it adds risk).
- **Ask box**: talk to it; `steer` adds a note to the running task; "write it up now".
- Same on Mattermost: `/jarvis <question>`, proposals and reports posted there.
- **Tabs** (2026-12-18): the page shows one section at a time under the header: Live (market,
  agents, what it may do, the core, thoughts, memory), Activity (neural view + behind the
  scenes), Needs you (approvals, what Jarvis changed, build next), Books, Lab, Code. Badges:
  waiting approvals on Needs you, code changes waiting on you on Code, "!" on Live when the
  kill switch is on. The ask box stays under every tab. The tab survives a reload and a link
  such as `/app/jarvis#lab` opens that tab.
- **Languages and hands-free** (2026-12-18): English, Hindi or Kannada (browser speech
  recognition `en-IN` / `hi-IN` / `kn-IN`). The picker only sets what the browser listens for;
  since 2026-12-20 Jarvis answers in the language most of the question's words are in
  (`indic.reply_lang`, web `langOfText`; Hindi / Kannada in English letters count, trading
  words and symbols count for nothing, a tie is English), so an English question gets English
  with Kannada picked. "English / mixed" (en-IN) suits mixed speech: it writes Hindi / Kannada
  words in English letters. The answer is read aloud with the voice of its own language. Hands-free reopens the mic after each spoken answer until
  a stop word, silence, or a tap. Heads-up alerts read aloud on other screens stay English.
- **Always listening** (2026-12-19, off by default): the mic stays open while the Jarvis page
  is open (the browser's continuous recognition, restarted when it ends, backing off after
  errors). Only phrases that open with the wake word, "Monkey" since 2026-12-20 (owner's
  choice; `WAKE_WORD` in web/src/voice.ts): "Monkey, …" / "hey Monkey …", also as Hindi and
  Kannada write it, are acted on; "Monkey" alone opens the mic for the question. One mic at a
  time: `listen()` waits for the last listener to let go before it starts (Chrome otherwise
  starts a deaf one), and ends a start that is never confirmed.
  Phrases the browser scores below 0.45 confidence are dropped. The mic pauses while Jarvis
  thinks or speaks (it never hears itself) and the screen is kept awake (Wake Lock). This is
  not speaker recognition: anyone who says "Monkey" is heard. Telling the owner's voice
  apart would need the raw audio and a voice model; the browser's recognizer gives neither.
- **Quick answers** (2026-12-19, engine/jarvis/quick.py): before a question is queued
  (POST /jarvis/ask, Mattermost /jarvis), plain rules check whether it is a fact the app has:
  price (mark, 1 h / 24 h change, 24 h range, nearest strong levels, daily regime), positions,
  open orders, P&L (equity, unrealized, bots today), trades today, bots, key levels, news,
  trend, agents, kill switch, why no trades (the decision log), AI spend, time, "are you
  awake". Those are answered from the same data as the tools and stored as a finished task
  (model `none`, trigger `quick`, $0, never queued); they work over budget and with Jarvis
  off. Words asking for a view (explain, should I, think, suggest, buy/sell, why did …),
  Hindi / Kannada script and questions over 16 words go to the AI; "think …" forces it.
- **Speaking reliably** (2026-12-19, voice.ts `speak`): Chrome can take an utterance and
  play nothing (long text with some voices; a queue left paused). Text is spoken in pieces of
  up to 160 characters (whole sentences where possible), a paused queue is resumed, local
  voices are preferred, and when nothing starts within 4 s it retries once with the default
  voice, then reports `onSilent` (a toast says what to check). "▶ Test voice" says a line and
  names the voice.
- **Feed and ask box** (2026-12-19): the behind-the-scenes feed lists the newest step first;
  Enter sends the question, Shift+Enter is a new line (not while an IME is choosing a word).
- **Screen commands** (2026-12-19, web/src/commands.ts): a typed or spoken command such as
  "open BTC 7 minute chart full screen with trendlines", "show the gold 1 hour chart with
  zones", "plot trendlines" or "go to positions" runs in the browser at once (no AI, works
  while Jarvis is off). It needs a verb (open / show / bring / go to / plot …) and a target
  (a chart, a timeframe, an overlay or a page); questions ("why …", "what …") always go to
  Jarvis. Chart commands set the chart's own switches (Auto trend, zones, value area, order
  blocks: the same localStorage flags the chart buttons use) and open /app/trade/<symbol>?res=
  or, for full screen, the chart's own page /app/chart/<symbol>?res=. Leaving the Jarvis page
  "show trendlines" / "auto trend" turns on the chart's automatic lines; "plot / draw
  trendlines" has Jarvis draw its own (below).
- **Text size** (2026-12-26, web/src/textSize.ts): "bigger text", "smaller text", "normal text" change the
  text size on this device in the browser (`kind: "text"`), like the theme: nothing on the server, so there
  is no server tool for it.
- **Screen commands, wider** (2026-12-19, owner: "any data that is available on the app should
  not use AI"): three layers, cheapest first.
  1. The free reader (commands.ts `parseCommand`) also takes Hinglish (dikhao, kholo, lagao,
     "BTC ka 7 minute chart"), more verbs (pull up, launch, view, take me to, give me, can I
     see …), synonyms (1hr, 15 mins, hourly, daily, TL, sup res, P&L / my trades page) and
     **verb-less phrases** made only of screen words ("BTC 7 minute chart", "gold 1 hour",
     "positions page", "trendlines on gold"; `screenPhrase`). Bare facts ("my positions",
     "btc price", "gold trend") stay quick answers; remarks ("btc chart looks weak") go to Jarvis.
  2. A near miss (`guessCommand`: a short sentence with a screen target that is not a clear
     command, e.g. "is the gold 15 chart there") asks **"Did you mean: open the gold 15m
     chart?"**: typed, a card with Yes, open / Ask Jarvis instead; spoken, Jarvis says it and
     listens once for yes / no (haan / nahi too). Nothing runs on a guess without a yes.
  3. Odd wording that still sounds like a screen request (engine/jarvis/screen.py
     `looks_like_screen`: ≤14 words, a screen word, no trade words) gets one structured call to
     the small model (`JARVIS_SCREEN_MODEL`, default claude-haiku-5-5, effort low, thinking off,
     a strict JSON schema; about $0.0001) before it would be queued for the deep model. A
     command comes back as `screen` in the ask reply and the browser runs it; "not a command"
     or an error queues the question as before (the call's cost is added to that task). Off
     with `JARVIS_SCREEN_AI=false`. The reader only reads; it can open a chart or a page, nothing else.
  Wordings layers 2 and 3 caught are stored as done tasks (`screen_guess`, $0; `screen`) and
  listed on the Jarvis screen under **Commands Jarvis had to guess** (GET /jarvis/screen-log),
  to add to the free reader later.
- **Jarvis's trend lines** (2026-12-19): on "plot trendlines" the chart runs the Auto trend
  swing rule (indicator/trendlines.ts: from the newest extreme through the newest lower high /
  higher low that no close has crossed) on its own timeframe's last 200 candles and saves the
  pair as ordinary drawings (red resistance, green support, solid rays, "Jarvis LH 7m"), plus
  the **short lines** (owner, 2026-12-19: "not just the outer ones"): through the latest lower
  high and the nearest earlier higher high, and the latest higher low and the nearest earlier
  lower low (small swings: 3 candles before, 2 after, among the last 80), no close through the
  line between them; dashed, lighter red / green, "Jarvis short HL 7m". When a close since has
  gone through one it is labelled "broken ↓ / ↑" and the note says a turn may be starting.
  Ids `jv-tl-…`; asking again replaces the set. Click one to move or delete it. The command reaches
  the chart through `ta.chart.cmd` (a chart that opens reads it) and the `ta:chart-cmd` event
  (a chart already open), used up by the first chart of that symbol, dropped after 20 s.
- **From any screen** (2026-12-19, components/JarvisAnywhere.tsx): with Always listening on,
  the mic also listens on every other screen and on the full-screen chart (the Jarvis screen
  keeps its own listener). Screen commands run at once; a question goes to Jarvis and the
  answer appears in a card bottom-right and is read aloud (with Read answers aloud on).
  "Jarvis" alone listens once for what follows. A pill bottom-left shows the mic is on; its ✕
  turns Always listening off. The mic pauses while Jarvis thinks or speaks.

## 7. Build plan

| Phase | What | Size |
|---|---|---|
| 1 | Migration (jarvis_tasks, jarvis_steps, jarvis_memory, jarvis_proposals); task engine with budgets and checkpoints; read + safe tools; triggers; Sonnet/Opus routing; API `/jarvis` (state, steps, ask, steer, proposals); the page with the live stream | 1 session |
| 2 | Memory and learning (checks, confidence, rules), morning plan + evening report, Mattermost `/jarvis`, bench | 1 session |
| 3 | Paper-change tools with undo, proposal cards with step-up, "build next" list for Claude Code sessions | 1 session |
| 5 | Setup review (second opinion on every bot trade that opens) and the chart watch (bitcoin and gold moves, strong key levels, regime changes; rules every minute, no AI until something happens) | built |
| 4 | Trading desk (regime, circuit breaker, pre-trade check, coach, playbooks; from claude-trading-skills, MIT), voice (browser speech in / out), new core animation | built |

Tests with each phase (unit: tier gate, budget cut-off, resume after restart; integration:
a trigger -> thought -> safe action with a fake model; API; e2e page with seeded steps).

## 8. Trading by stages (owner's goal, 2026-12-18)

The owner's goal: once Jarvis has matured and proven itself, it trades by itself (patterns,
key levels, profit). It is earned in stages; each needs the one before and the evidence.

| Stage | What | Status |
|---|---|---|
| 1 | Its own PAPER book: `take_trade` (tier trade; strategy `jarvis`, mode paper) from chart events and the morning plan; closed at stop / target by the paper bot; R recorded; `my_book` shows the record and the autopilot's readiness checks; its second opinions on other bots' trades are graded (jarvis_verdicts) | built |
| 2 | "I'm ready": `book.propose_ready` (rules, every 10 min) puts one `jarvis_live` proposal up when its paper record passes every readiness check and the book is paper; again at most every 3 days. Approving goes through PUT /jarvis/book (readiness again + step-up) | built |
| 3 | Live: when the owner turned the book live (`jarvis_book.mode`), `take_trade` sends an order intent (origin `jarvis`, market + bracket) through Risk -> Execution with the LiveDesk; no Delta key in the jarvis container. Caps: live_risk_usd (2, max 50), live_max_day (2 a day across symbols, max 10); never on a symbol with a position or a working entry; kill switch, Risk limits and testnet / production as always. `book.sync_live` (every 15 s) records the refused entry / the fill / the bracket's exit and R; 3 live losses in a row or -2R in a day put it back to paper (jarvis.demote) | built |

Stage 1 guards (engine/jarvis/book.py, all in code): market entry at the last price; stop on
the right side 0.1-5 % away; target >= 1.2R; sized to JARVIS_PAPER_RISK_USD (5); one open
trade per symbol; JARVIS_PAPER_MAX_DAY (4) a day per symbol; refused while its own circuit
breaker is halted / cooling down; refused without the product's contract value. A unit test
checks its only order path is the LiveDesk entry behind `mode == "live"`, that it never
modifies, cancels or closes, and that nothing in the engine sets the book live (only the
owner, through the API with step-up). Jarvis's own trades are one book of its own; it does not
steer the other bots.

## 9. The owner's own positions

Every position the owner opens by hand (not a bot's, a strategy's or its
own: `watch.held_by_bot`) gets a check: the alerts agent's `position.opened` becomes a
`position_<SYM>` thought (deep model; positions, pre_trade_check, regime, key levels; four
short sentences meant to be read aloud). The chart watch then checks each such position every
minute (`watch.position_flags`): no stop-loss order 2 minutes after it opened
(`position.nostop`), 75 % of the way to its stop (`near_stop`), 80 % of the way to its target
(`near_target`); once an hour each, then the usual cooldown and budget. The answers are posted
(Mattermost, in the same message as the alert: see PLAN.md §4.7 "One message per event") and served by GET /jarvis/heads-up; the app's heads-up card
(web/src/components/JarvisHeadsUp.tsx) shows them on every screen and reads them out when
"Read answers aloud" is on. Jarvis cannot change the owner's positions. JARVIS_POSITIONS=false
turns this off.

## 8a. Languages (2026-12-20)

English, Hindi and Kannada (the picker on the Jarvis screen sets what the browser listens for).
Screen commands and quick answers read Hindi / Kannada through one word list
(`engine/jarvis/indic.py` + `indic_words.json`, the same file in `web/src/indicWords.json` for
`web/src/indic.ts`): each word becomes its English word, by its start (Kannada endings), then
the English rules run. Replies come in the picked language: commands ("ತೆರೆಯುತ್ತಿದ್ದೇನೆ"),
fixed quick answers (written), data quick answers (one small-model translation), AI answers
(the language rule in the prompt). A new screen word or quick answer gets its Hindi and Kannada
words in the list in the same change.

## 8b. The free brain: answers without the AI, learned every day (2026-12-20)

Trading questions repeat, so most need no AI. `/jarvis/ask` tries, in order, all at $0:
1. quick answers (`quick.py`): price, positions, P&L, orders, time, news, trend, levels, kill
   switch, bots, budget, why no trades;
2. `brain.py`: the Time Machine ("odds if I short gold at 2650, stop 2660, target 2630" -> `odds`),
   built-in rules for read tools (report card, edge check, circuit breaker, entry-guard stats,
   coach, my day, health, backtest results, Jarvis's book), then **learned answers**;
3. only then the AI.

Learning (`brain.train`, code only): once a day after midnight IST the Jarvis agent (even with
the AI off) groups the owner's questions the AI answered in the last 60 days, typed or spoken
(`jarvis_tasks.via`), any language (compared as English words without filler and symbol
names). A wording asked 2+ times and answered with the same read tools (no action, at most 3
tools, arguments only symbol / scope) 80%+ of those times becomes a row in `jarvis_learned`
(migration 0056): next time those tools run and their text is the answer. A close wording
(75% word overlap) counts. Never learned or answered free: questions with "why", "should",
"what if", advice, plans, comparisons, numbers (except the Time Machine), and anything that
would need a non-read tool. Jarvis page, Live tab: "Questions Jarvis answers free" (this week's
free share, spoken vs typed, each learned answer with an on/off box: off stays off; "Train
now"). API: `GET /jarvis/learned`, `PUT /jarvis/learned/{id}`, `POST /jarvis/learned/train`.
Jarvis reads it with `learned_answers`.

## 9a. Your guards: trail stop, part profit, losing hours, edge check (2026-12-20)

Everything the platform does is wired to Jarvis (CLAUDE.md: every new feature gets a read
tool, and safe / propose actions by tier). For the features of 2026-12-20:

| What | Read | Jarvis may do (safe, undoable) | Only with your OK (card) |
|---|---|---|---|
| Trail stop / part profit per position | `positions` shows each one (its own choice, else the Risk switch) | `my_position_plan`: switch ON (needs the stop-loss) | `propose(plan_off)` |
| The same for every trade (Risk page) | `report_card`, `positions` | `tighten_my_guards`: my_trail_all / my_partial_all / trailing_stop ON | `propose(risk_limits)` |
| Leave positions opened on Delta itself alone (`leave_external_positions`) | `positions` (says "left alone") | `tighten_my_guards`: switch it OFF (the app protects them again) | `propose(risk_limits)` to switch it on |
| Losing hours (warn / block) | `report_card`: results by hour IST, the hours it suggests | `tighten_my_guards`: add hours, warn -> block | `propose(risk_limits)`: fewer hours, block -> warn / off |
| Report card (History -> Report card) | `report_card` (same numbers as the screen) | - | - |
| "What's happening on the chart?", "read the chart" (also क्या हो रहा है / ಏನಾಗುತ್ತಿದೆ) | `chart_story`: the chart's 💡 Explain popup as words: trend on 15m / 1h / 4h / 1d, 1h RSI, SMC structure and its latest signal, big trades of the last hour (buyers vs sellers), the nearest walls, the day's range, a bottom line (who is in control, what fits, where the view is wrong) and a BUY / SELL / WAIT call with entry, stop and target from the walls; rules only, free, also a quick answer | - | - |
| "Where are the big buyers / sellers?", "any walls?" | `big_players`: walls in the order book now (big resting limit orders within 1.5 % of the price, $ size, how long they stood) and ones pulled recently, plus the big trades (market orders far above the usual size) of the last hours, buys vs sells; same data as the chart's Big orders layer | - | - |
| "How are the alerts doing?", "did that call work?" | `call_scorecard`: the Mattermost signal alerts' BUY / SELL / WAIT calls, graded on candles (2R before the stop within 48 h): how often FOLLOW calls reached 2R and WAIT was right, per alert kind, the latest calls with why each passed or failed, and which symbols the alerts watch | - | - |
| "Buy or sell now?" from the chart chat (the small 💬 button, beside the time on a computer and bottom right on a phone, then Ask: a floating window, drag it anywhere; on a page without a chart it is a general question) | `/jarvis/ask` with `chart: {symbol, res}`: Claude first (`chat: true`), the free answers only for a plain fact (`quick.plain_fact`) or when Claude can't (`free: true` / off / budget: `chart_story`), for that symbol; else the AI reads the chart with its tools (market, key_levels, smc, odds, regime, pre_trade_check) and gives BUY / SELL / WAIT with entry, stop, target, R:R and what proves it wrong. A suggestion: it places nothing | - | - |
| "What if the app had managed my trade" (own trades, also ones placed on Delta itself) | `what_if_app`: each trade replayed with the Risk page's stop / target, then trailing, then part profit, against what happened; worst / best price and the biggest 1m spike | - | - |
| Edge check for bots (Bot -> Analysis) | `edge_check` | `pause_strategy`; `tighten_my_guards`: edge guard alert -> pause | `propose(risk_limits)`: guard off, leave a bot out |
| Weekly tune-up (strategies re-tested, alert kinds judged; Sundays 00:30 IST, `server.sh strategy-tuneup`) | `strategy_tuneup` (each strategy's latest verdict: kept, change proposed with before / after R, too few trades; the doubted alert kinds; how the live settings did on older prices: "which strategies lost on older prices"); `call_scorecard` | `doubt_alert_kind` (an alert kind's calls say WAIT; undo) | the tune-up's own cards: `strategy_params` (a setting change, approved through the Strategies route, step-up when it trades), `alert_trust` (a doubted kind's calls back) |
| Paper tuner (every night 02:00 IST: strategies in the paper state improve their own paper settings) | `paper_changes` (each change with before / after R, its id, undone or not; the last pass; the live suggestions waiting on the Weekly review page; which paper settings differ from live and how far each is from a copy-to-live card) | `paper_undo` (paper tier, not safe: the settings from before can be looser or tighter; undo) | the app's own `strategy_params` cards only: the weekly tune-up's, and "Copy to live" once a paper setting is proven (papertolive.py) |
| What a lot is worth (Risk page, "What a point is worth") | `lot_value` (free answer: "how many lots for $1") | none (a fact) | none |
| Setup alerts and the chart picture on trade alerts (Mattermost) | `entry_setup` (levels, why, how the stop and target were set) | none (only information) | none: the stop and target points are the owner's Risk page table |
| What the missed ideas would have made (Bot -> Ideas) | `missed_ideas` (free answer: "what about the missed ideas", "what did I miss") | `doubt_alert_kind` when a type keeps losing (its calls say WAIT; undo) | `alert_trust` (a doubted type's calls back) |
| Bot phases and settings history (Bot -> Overview, "Where each bot is") | `bot_journey` (free answer: "which phase are the bots in", "are my bots improving", "settings history") | `pause_strategy`; a tuner change goes back with `paper_undo` | the `strategy_params` cards above |
| Claude models (which one each task uses, what answers when one is gone, the weekly check; Weekly review page) | `model_status` (free answer: "which model", "model status") | - | none: only the owner changes a model, in `.env` |
| The challenge, app against you (History -> Challenge) | `challenge_board` (last 30 days: both sides in R before fees, the leader, the latest duels and why; same numbers as the screen) | - | - |
| Your bots on 2020 to 2023 (Bot -> Overview: R per year on prices no bot was tuned on, from a fixed file made by engine/scripts/old_years.py) | `old_years` (free answer: "which bots are losing", "older years"; who lost every year and still trades) | `pause_strategy` on a loser, with undo | none: turning one on again is the owner's |
| Shadow account (History -> Report card: own trades under fixed rules, in dollars) | `shadow_account` (free answer: "shadow account") | - | the owner's guards as before (`propose` risk_limits) |
| Worst-drop check (each bot under test: broken or only unlucky) | `quality_book` (free answer: "worst drop") | `pause_strategy` | none |
| The bots (Bot page) | `bots` (free answer: "are the bots running"; each one on or off, R today / 7 / 30 days) | `pause_strategy`, with undo | none: turning one on is the owner's |
| Bots removed on 2026-12-26 (PLAN §4.9) | `trades` (their history) | - (gone; an old card or undo says so) | - |
| Confluence with room (paper: 4x wider stop, 1R trail; Bot -> Ideas) | `quality_book` (free answer: "wide stops"), the lab's rows | `pause_strategy` `confluence_wide`, with undo | none: paper only; taking it live is not built |
| Quality book (Bot -> Overview, "Bots under test": Confluence with room, OB zones trailing, OB bands; one position per symbol) | `quality_book` (free answer: "quality book"; R after fees, trades a week, members on / paused, STRONG alerts' paper record) | `pause_strategy` works on its members | none: members are fixed in code (registry KEPT) |
| Self-improvement of the paper bots' exits (Weekly review; off by default) | `self_improvement` (free answer: "is self improvement on"): what is tested, kept, dropped, taken back | `pause_self_improvement` (off; undo) | `propose` kind `self_improve` (on; paper only, no code) |
| Exit scoreboard: every idea with each exit version (Weekly review) | `exit_scoreboard` (free answer: "show the scoreboard") | none: it only measures | none |
| STRONG and calm-month signals (chart layer "Strong", Bot -> Ideas) | `strong_signals` (free answer: "strong signals", "is the month calm"): BUY / SELL / WAIT now, entry, stop, exit, result, calm or not; the screen command "with strong signals" | `pause_strategy` `conviction_calm`, with undo | none: paper only |
| Trade box (chart layer "Trade box") | `trade_box` (free answer: "trade box on gold"): the running STRONG or PROBABLE with entry, stop, target and points | the switch: "show / hide the trade box" | - (information only) |
| One signal (chart layer "One signal", on from the start) | `trade_box` | the switch: "hide the noise", "clean chart", "show everything" | - (information only; it places nothing) |
| Reversal notice (4h trend turned against a running STRONG) | `trade_box` says it | - (one notice per trade, nothing to switch) | - (closes nothing) |
| Stop alert (a running STRONG's stop passed the entry, then each further first risk) | `trade_box` says the stop | - (a few per trade, nothing to switch) | - (moves nothing) |
| Second chance into a running STRONG (missed entries) | `trade_box` says it | - (one per trade) | - (places nothing) |
| Confirmation test (paper only) | `confirm_test` (free answer: "confirmation test on gold") | - (alerts and paper results only; the owner sets it on the chart) | - |
| MACD pane (chart layer "MACD") | `macd` (free answer: "what does the MACD say on gold") | the switch: "show / hide macd" | - (information only) |
| Reversal patterns (chart layer "Patterns") | `chart_patterns` (free answer: "any double top on gold", "chart patterns"): forming or complete, the level it needs, target, where it is wrong, result, its past record; the screen command "show reversal patterns" | none needed: it only draws | none |
| What the alerts learned from their own results (daily, Bot -> Ideas) | `alert_learning` (free answer: "what did the alerts learn", "how many ideas were right"): right / failed / missed / loss avoided and R per kind and symbol, doubted kinds, lessons | `doubt_alert_kind` (a kind, or `kind:symbol`); lessons switch on by themselves after later calls prove them (undo) | `alert_trust` (a doubted kind back) |
| Quality trades only, on paper (Bot > Overview) | `paper_quality` (free answer: "no paper trades today"): who may trade, what was held back and how it would have ended | `paper_quality_only` (on; undo) | `propose` kind `paper_all` (every paper bot again) |
| Only STRONG and PROBABLE alerts (Settings > Alerts; which trade ideas reach the phone and Mattermost) | `phone_alerts` (free answer: "are only strong alerts on", "no alerts today"): on or off, what stayed in the app in 7 days, the last one sent | `strong_alerts_only` (on; undo) | `propose` kind `all_alerts` (every idea again) |
| Conviction score and Claude's review of STRONG alerts (send / hold before the phone) | `conviction_board` (the graded record, each review, the R of the held ideas and of the WAITs for the 1h trend) | - | - (Claude can only hold an alert back, never add one) |
| Morning verdict (Mattermost, every day 06:00 IST) | `morning_verdict` (free answer: "morning", "daily verdict", "how did yesterday go"): yesterday's duels, 30-day totals, who is ahead and why, the one decision waiting | - | none of its own: it points to the card or page that has the choice |
| Claude's signals (every 10 min, BTCUSD and gold, by the strategy of the week) | `claude_signals` (strategy and why, last signals, how many reached 2R); `call_scorecard` | `doubt_alert_kind` on `signal.claude` (calls say WAIT, phone quiet; undo) | none: the strategy is chosen by the tune-up's evidence |
| Nightly research (spare Claude usage, 01:30 IST; ideas tested on graded calls and trades) | `research_notes` (last night's ideas: holds / weak / fails / too few, before / after R) | `doubt_alert_kind` (when a kind keeps failing) | none of its own: looser changes stay the owner's, through the existing cards |
| Claude's idea desk (Bot -> Claude's ideas: strategies Claude writes from the charts, tested by code, paper traded; nightly 02:30 IST on spare usage) | `idea_desk` (free answer: "claude's ideas", "idea desk": each idea, its tests (also on 2020 to 2023), paper record after funding, how sure it is not luck, proven or stopped) | `ask_idea_desk` (a session now); `pause_strategy` with `ai_idea_<n>` | none: paper only. `test_strategy_idea` (paper tier) tests one idea of yours or Jarvis's and paper trades it if it holds; refused in a thought that read news |
| Position-risk cap (Risk page: the most one position may lose at its stop; warn or block) | `positions` (open risk at the stops) | `tighten_my_guards`: position_risk_mode warn -> block, max_position_risk_pct lower | `propose(risk_limits)`: higher cap, softer mode |
| Entry tags (Bot -> Overview: against the 4h trend, far from a zone, no room, tight stop) | `entry_tags` (R with and without each tag, verdict) | - | none: they only measure |
| Stop and target checks: min stop distance, min reward : risk, daily loss counting the stops (Risk page) | `positions` (open risk at the stops), `pre_trade_check` | `tighten_my_guards`: min_stop_pct / min_rr higher, daily_loss_at_stops ON | `propose(risk_limits)`: lower / off |
| Time Machine odds for a plan (ticket line) | `odds`; `pre_trade_check` adds it when a stop is given (target default 2R) | - | - |
| Time Machine, both sides (chart band) | `odds_both_sides` (stop / target points from the price now) | - | - |
| SMC layer on charts (structure, fair value gaps, sweeps, buy / sell signals), its backtest | `smc` (symbol, minutes 1-240; adds the newest lab verdict); `backtest_results` (SMC rows); `playbook(smc_glossary)` (the ? Guide's words: BOS, CHoCH, FVG, sweeps, premium / discount, OB); screen command "show smart money / fvg / smc" (also Hindi / Kannada) turns the layer on or off | - (ideas only; nothing to undo) | - |
| Bull vs bear debate (setup second opinions, the order card's Debate button) | `playbook(debate)`; the setup trigger asks for it; `POST /jarvis/debate`; `debates` (each chart debate, its verdict and what the price did; AGREE / DISAGREE accuracy) | - | - (advice only; never an order) |
| Lock-screen P&L per phone and the live P&L app's phones (Settings > Alerts) | `lock_screen_pnl` | - | - (only the owner switches it) |
| Free brain (Jarvis page) | `learned_answers` | - | - |

Undoing a stricter guard or a strategy pause loosens, so it asks for the step-up code. A
card approves through the screen's own route (PUT /risk-limits, the Positions switch), with
the same checks. The part close itself is still an order intent from the trail manager through
Risk -> Execution; Jarvis never sends it.

## 10. The backtest lab (2026-12-18)

"Backtest all our strategies" (said or typed to Jarvis, or the Jarvis screen's panel 12 button)
runs every strategy that has a backtest on BTCUSD and XAUTUSD: the two bot strategies with
their saved settings (engine/backtest), FRVP POC retests (2R, stop to entry at +1R), and the bot's
idea strategies as it paper-trades them: Confluence (30m, 2R), Confluence STRONG and the four
missed-idea types (near miss, trend reversal, retest, false break). Those are replayed with
the live alert code on a rolling window every 5 days (no look-ahead past each step), each idea
traded with its stop and a 2R target on 1m candles (stop to the entry at +0.8R, as the
paper trades do), one open at a time. History is
Bybit's (`BYBIT:<symbol>`, years, loaded by `server.sh bybit-load` and checked against Delta
by `bybit-check`; default 2 years, up to 3) or Delta's own stored candles (up to 2 years: `server.sh history` loads them).

- Tools: `backtest_all` (tier safe: it only reads candles) queues a run in jarvis_backtests;
  `backtest_results` (read) gives the summary and one line per strategy and symbol.
  POST / GET /jarvis/backtests do the same for the app. One run at a time.
- The jarvis agent (`keep_lab`, every 5 s) starts a queued run in its own process
  (`python -m engine.jarvis.lab <id>`), so a run of a few minutes never stalls Jarvis; when it
  ends the result is posted (`jarvis.backtest`, Mattermost) and the heads-up card says it
  aloud. A run cut off by a restart is marked failed ("ask again").
- Verdicts by fixed rules, after fees (no AI): too few trades (< 30); losing (R per trade
  <= 0); promising (>= +0.10R, profit factor >= 1.3 and both halves of the period positive);
  otherwise not proven. A backtest is evidence for a paper trial, never by itself a reason to
  go live; Jarvis says so.


## 11. The deploy flow: code changes by asking (2026-12-18)

"Jarvis, add X" / "fix Y" ends with the change running on the server, with the owner in
charge of every step that changes something (engine/jarvis/codeflow.py):

1. **Draft.** Jarvis's `request_code_change` tool (tier propose: it only writes a row) or the
   owner (POST /jarvis/code) drafts a title, what to change and why, and how to tell it works.
   Withdrawals, keys/secrets and production defaults are refused. At most 3 in flight.
   The Build next panel (Needs you tab) drafts one too: the ticked ideas become ONE change
   (POST /jarvis/ideas/send; each idea with its reason and evidence). Those ideas leave the
   list (status `sent`, with the change's id) and come back if the change is rejected,
   cancelled or not made. "I built it" / "Dismiss" only take an idea off the list;
   "Show ideas taken off the list" brings one back.
   **Nothing built twice:** a commit on main with `Jarvis-Change: #N` / `Jarvis-Idea: #N`
   lines (a Claude session building it directly) makes the watcher mark that draft `built`
   (comment + close its issue if it was sent) and the idea done; it scans main every 5 min.
   The issue body also tells Claude on GitHub to check for such a commit first.
2. **Send** (owner, step-up): the API opens a GitHub issue that mentions `@claude`, with the
   request and the CLAUDE.md / PLAN §0 rules. `.github/workflows/claude.yml` (only for the
   repository owner) runs Claude Code on GitHub's runners with Postgres and Redis, so it can
   run `scripts/check.sh`; it commits on a `claude/issue-<n>-...` branch and never merges.
3. **PR and CI** (the watcher in the API process, every 60 s): once that run has finished and
   the branch exists, it opens the pull request (which runs ci.yml) and follows its checks.
   Green -> "Change ready" with the files changed (screen, Mattermost). Red -> "tests failed":
   the owner asks Claude to fix it with an `@claude` comment on the PR, or cancels. No branch
   after the run -> "not made" (Claude may have asked a question on the issue).
4. **Merge & deploy** (owner, step-up, type DEPLOY, optionally "when flat"): the API squash-
   merges exactly the commit CI tested (GitHub refuses if the branch moved; then it is tested
   again). The watcher waits until the deployer sees the merge on main with green CI and
   queues the normal deploy (health check, automatic roll back). The issue is closed when it
   is running.

The GitHub token (`JARVIS_GITHUB_TOKEN`, fine-grained, this repository only) is set only on
the API container; the Jarvis agent, which runs the model, never holds it, and its tool cannot
send, merge or deploy (a test checks the tool's source). Setup: docs/SERVER_RUNBOOK.md,
"Jarvis deploy flow". Screen: Jarvis panel 13, "Code changes".

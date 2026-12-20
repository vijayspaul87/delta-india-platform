# Changelog

## [Unreleased]

### Added (P&L on the locked phone)
- Settings > Alerts, per phone (alerts on): "P&L on the lock screen": Off (default), "Profit /
  loss only (no amounts)" (BTC long ▲ · Gold short ▼) or "With amounts" (Open P&L +$9.30 ·
  BTC long +$12.40 · Gold short −$3.10 · Today +$25.00). One quiet notification that replaces
  itself at most every 5 minutes while positions are open, and says "Flat" once when the last
  one closes. Android shows it in place; on iPhone it needs the app on the Home Screen and each
  update arrives as a new notification. A real clock-style widget would need a native app.
  Jarvis can see it (`lock_screen_pnl`).

### Added (Jarvis's free brain: answers without the AI, learned every day)
- More questions are answered from the app's data with no AI ($0), even with the AI off:
  "show my report card", "is any strategy losing its edge", "circuit breaker on gold?", "what
  did the backtest find", "how are the services", "my day so far", and the Time Machine:
  "odds if I short gold at 2650, stop 2660, target 2630" (Hindi and Kannada too).
- **Jarvis learns every night** from your questions, spoken or typed: a question you asked twice
  that the AI answered from the same data is answered free from then on (close wordings too).
  "Why", "should I", plans and advice always go to the AI; nothing free ever acts.
- Jarvis page, Live tab: "Questions Jarvis answers free": this week's questions, how many went
  free, spoken vs typed, what it learned (each with an on/off box) and "Train now". Jarvis can
  read it (`learned_answers`).

### Added (Time Machine odds and stop / target checks)
- **Time Machine** under the Trade ticket preview and the phone order sheet: once entry, stop
  and target are set, "Time Machine: Leans toward the stop · target first 31% · stop first
  52% · still open 17% after 8 h · average -0.08R". It replays your plan 10,000 times from the
  last 60 days of this symbol at the same time of day (and on each real past day). A
  simulation, not a prediction. Jarvis: `odds`, and `pre_trade_check` adds it. Idea from the
  day-trader-skill Time Machine (MIT), with a fairer verdict (by average R).
- **Stop and target checks** (Risk page, new section): a stop closer than 0.05% to the entry
  is refused (`min_stop_pct`); optional minimum reward : risk measured from the price now, not
  the price when you typed (`min_rr`, off by default; the ticket shows "Reward : risk from the
  price now"); optional "Daily loss counts what the stops would lose": today's loss + every
  open position to its stop + this order to its stop must stay under the daily cap (off by
  default). Jarvis can only make these stricter (`tighten_my_guards`); looser goes on a card.
  `positions` tells Jarvis the open risk at the stops.

### Added (Jarvis in Hindi and Kannada: screen commands and quick answers)
- **Screen commands in Kannada and Hindi**: "ಚಿನ್ನದ ಹದಿನೈದು ನಿಮಿಷದ ಚಾರ್ಟ್ ತೆರೆ", "ಬಿಟ್‌ಕಾಯಿನ್
  ಚಾರ್ಟ್ ಫುಲ್ ಸ್ಕ್ರೀನ್ ತೋರಿಸು", "ಪೊಸಿಷನ್ ಪೇಜ್ ತೆರೆ", "बिटकॉइन का पंद्रह मिनट का चार्ट खोलो" now
  open the chart or page at once, free, like the English ones (before, Kannada went to the AI,
  which could only talk). Jarvis says "ಚಿನ್ನದ 15m ಚಾರ್ಟ್ ತೆರೆಯುತ್ತಿದ್ದೇನೆ" / "गोल्ड का 15m चार्ट
  खोल रहा हूँ"; "Did you mean …?" is asked in your language and hears ಹೌದು / ಇಲ್ಲ, हाँ / नहीं.
- **Quick answers in Kannada and Hindi**: price, positions, orders, P&L, time, news, trend,
  levels, kill switch, "why no trades" asked in Kannada / Hindi are answered from the app's data
  as in English. Time, kill switch, "are you there" and "didn't catch that" are written in both
  languages (free); the data answers are translated by the small model (about $0.001 each,
  counted in the day's budget; English if that fails).
- One word list for both (`engine/jarvis/indic_words.json`, the web app keeps a copy; a test
  keeps them the same): Kannada endings (ಚಾರ್ಟನ್ನು, ನಿಮಿಷದ) and Kannada / Hindi digits work.
  Wordings it still misses show in "Commands Jarvis had to guess" as before.

### Added (your own trades: trail stop, part profit, report card, losing hours; bots: edge check)
Each one is a tick box on the order (or the position) and a switch on the Risk page; the box
wins for that order.
- **Trail stop** (Trade page bracket, phone order sheet, chart card; needs a stop-loss): the
  position that order opens trails its stop-loss on Delta: break-even plus fees at +1R, then
  2 ATR (15m) behind the best price from +1.5R, never closer than half the risk, never past the
  price. A **Trail** box on each position turns it on / off later. Risk page: "Trail stop on
  every order of yours" (the box then starts ticked) and the four "Your orders" numbers.
- **Part profit** (same places, "Part profit (50% at +1R)"): once the price is 1R in profit,
  50% of the position closes at market (once per position); Delta's bracket keeps the stop and
  target on the rest. Risk page: on for every order, at how many R, how much (10-90%).
  Positions show "Part taken ✓" after.
- **Report card** (History -> Report card): your own closed trades (bots left out) by hour
  (India time), weekday, symbol, long / short, with / against the 4h trend and how long you
  held, with win rate, net after fees and R; a few plain-English findings; and **fills against
  your plan** per trade: planned vs filled entry, stop vs stop-out price (slippage in bps), fees.
- **Losing hours**: pick them on the Risk page, or press "Warn me" / "Block my orders" under
  the report card's hour bars. Warn: the ticket shows the warning and needs "Trade anyway"
  ticked for that order. Block: Risk refuses your orders that add risk in those hours (closing
  always works; bots are not affected).
- **Edge check** (Bot -> analysis): every bot / strategy's last 20 trades against its own
  record; when it is losing lately and clearly worse than before, you get an alert (default),
  or with "pause" it is paused too (autopilot / Jarvis: alert only, they pause on their own
  page). Once a week per strategy; a skip list on the Risk page.
- The global trailing switch now covers bot and strategy trades only (live bot and Jarvis
  trades, bot paper trades); your own positions trail only by the box or your switch.
- Migrations 0053 (`position_plans`), 0054 (`edge_checks`). Step-up: switching any of these
  protections off, fewer guarded hours, block -> warn, alert -> off, or skipping strategies.
- **Jarvis knows all of it** (ask it, or it acts by itself): "how am I trading?" reads your
  report card; "is any strategy losing its edge?" reads the edge check; Positions answers say
  which positions trail / take part profit. On its own it may only add protection, each with
  an undo on the Jarvis screen: switch trail stop or part profit **on** for your position (it
  needs the stop-loss), add losing hours or turn warn into block, turn the edge guard to pause,
  pause a fading strategy. Anything looser (fewer hours, block off, trail / part profit off)
  comes as a card you approve (with the code when it loosens) or reject. Undoing a stricter
  guard or a pause asks for the code too. Migration 0055 (the two new card kinds).
- From now on every new feature comes wired to Jarvis the same way (a rule in CLAUDE.md and
  the ship checklist).

### Fixed / changed (Jarvis screen deaf until a click; wake word "Monkey")
- **The Jarvis screen only listened after a click** (every other screen was fine): the other
  screens' listener stays open as you move between them, but opening the Jarvis screen hands
  the mic from it to the Jarvis screen's own listener, and Chrome starts a listener asked for
  while the last one is still letting go without an error and then hears nothing. `listen()`
  now hands the mic over: the last one lets go first (at most 1.5 s), then the new one starts;
  a start Chrome never confirms (no `onstart` in 5 s) is ended and retried by itself.
- **The wake word is now "Monkey"** ("Monkey, why no BTC trades?"; "hey monkey", and the ways
  Chrome writes it, in English, Hindi and Kannada); "Jarvis" no longer wakes it. The page is
  still called Jarvis. "Monkey" alone gets the free "I'm listening" answer.

### Changed (one message per event; the whole AI bill)
- **One message per event instead of two.** When Jarvis comments on an alert (a bot trade
  opening, a chart level / move / regime change, your own position), the alert waits up to
  90 s (`ALERT_JARVIS_WAIT_S`) and goes out once, with Jarvis's view in the same Mattermost
  card, push and ntfy message. When Jarvis won't comment (cooldown, budget, off) it says so at
  once and the plain alert goes straight out; a late view still arrives on its own; held
  alerts go out on a restart; danger alerts never wait. `ALERT_JARVIS_WAIT_S=0` = as before.
- **`server.sh jarvis-spend` shows the whole AI bill**: Jarvis's thoughts plus every other AI
  call (market check-ins, trade reviews and questions, the weekly digest, the analyst), now
  recorded with their cost in a new `ai_usage` table (migration 0052).

### Fixed (Jarvis listening on its own screen; the wake word cost money)
- **Always listening stopped on the Jarvis screen** (it worked on other screens): when Chrome
  refused to start the mic (the previous screen's listener still held it), the Jarvis screen
  never tried again. Both listeners now retry, slower each time, and let go of the mic at once
  when a screen closes.
- **"Jarvis", "hey Jarvis", "hello Jarvis" on their own were sent to the AI** (about $0.05 each
  on Opus). The wake word and greetings alone now get the free "I'm listening" answer.
- **One or two misheard words** ("Sel Karen") were a paid question too: now Jarvis asks to
  hear it again, for free. Short follow-ups ("yes", "why", "do it", "think gold") still go
  to the AI.
- "Did you mean …?" no longer catches questions ("what's the btc trend"); those stay free
  quick answers or go to Jarvis.
- **Your questions now go to Sonnet 5.5** (`JARVIS_ASK_MODEL`, about half Opus's price,
  nearly as good); Opus stays on the morning plan, the evening report and live money. Set
  `JARVIS_ASK_MODEL=` (empty) in `.env` to answer questions on Opus again.
- `bash scripts/server.sh jarvis-spend [n]`: today's Jarvis spend by kind and model, and the
  last n paid thoughts with their cost.

### Added (Astral themes)
- **Four Astral themes with the Neural HUD look** (corner brackets, mono labels, square
  corners, glass panels), in vibrant colours: **Nebula** (magenta / violet), **Solar** (amber /
  flame), **Pulsar** (lime / teal), and **Astral Daylight** for direct sunlight: a matte
  near-white page, near-black text, thick dark lines and deep colours (every text colour at
  least 7:1 contrast), with no glow, blur, gloss or shadows. Pick one in the theme menu at
  the top. Jarvis's screen takes the theme's colour. On light themes the chart's pale minor
  trend lines turn deep teal.
- **Deep-space backdrops** for Nebula, Solar and Pulsar: a nebula with a bright star cluster,
  stars with diffraction spikes and small galaxies, drawn for the app in each theme's colours
  (web/scripts/astral-art, ~70 KB each). It sits behind smoked-glass panels and stays still
  while the page scrolls, phones included. Daylight keeps a plain matte page.
- **Full-screen chart: the rail's menus stay open** (symbol, timeframe, …): opened with a
  click, a menu stays until you pick, click elsewhere or press Esc; opened by hovering, it
  waits a moment before closing, so the mouse can reach it. Menus are solid in the glassy
  themes.
- The HUD shapes are now shared (`data-look="hud"`), so all five HUD themes look alike apart
  from colour. Fixed: in a HUD theme the phone's LONG / SHORT buttons had lost their green /
  red.

### Changed (2 years of Delta history for the lab)
- **The backtest lab tests up to 2 years of Delta's own candles** (was 1 year): Delta serves
  about 2 years of 1-minute bitcoin history (gold since April 2026). Load it once with
  `bash scripts/server.sh history`; running it again fetches only what is missing.

### Added (Jarvis understands more ways to ask for a screen)
- **More wordings open charts and pages for free**: Hinglish ("BTC ka 7 minute chart dikhao",
  "orders kholo", "gold par trendline lagao"), more verbs (pull up, launch, take me to, can I
  see …), 1hr / 15 mins / hourly / daily, and short phrases with no verb ("gold 1 hour chart",
  "positions page", "trendlines on gold").
- **"Did you mean …?"** for near misses ("is the gold 15 chart there"): a card with Yes, open /
  Ask Jarvis instead, or out loud by voice (answer yes or no). Nothing opens on a guess alone.
- **A tiny fallback for odd wording**: a short sentence that sounds like a screen request but
  isn't recognised is read by the smallest model (about $0.0001) instead of the deep one;
  anything that is not a screen request goes to Jarvis as before. `JARVIS_SCREEN_AI=false`
  turns it off.
- **Commands Jarvis had to guess**: a list on the Jarvis screen of the wordings that needed a
  guess or the small model, to teach the free reader later.

### Added (quick answers: facts from the app's data, no AI)
- **Prices, positions, orders, P&L, levels, news, trend, the bots' results, agents, the kill
  switch, "why no trades", the time and "are you awake" are answered at once from the app's
  own data, for nothing**, typed, spoken or from Mattermost. On 2026-12-19, 26 such questions
  cost $2.04 of the $3 day. They work with Jarvis over budget or off, and show in Thoughts as
  "quick answer · no AI · $0". A question asking for a view ("explain", "should I", "what do
  you think", "why did …") still goes to the AI; start with "think" to always ask the AI.

### Fixed (Jarvis's voice on desktop Chrome)
- **Answers that showed but made no sound.** Chrome sometimes accepts speech and plays
  nothing (long text with some voices, or a speech queue it left paused), so "Jarvis is
  answering" stayed on in silence. Answers are now read in short pieces, a paused queue is
  resumed, the computer's own voices are preferred over Chrome's online ones, and if nothing
  starts within 4 seconds Jarvis tries once more with the browser's default voice, then says
  what to check instead of staying silent. A **▶ Test voice** button on the Jarvis screen
  says a line and names the voice used.

### Added (Jarvis draws trend lines; "Jarvis, …" from any screen)
- **"Plot trendlines"**: Jarvis draws its own trend lines on the chart from the latest swing
  highs and lows (red through lower highs, green through higher lows), saved as your drawings:
  move, keep or delete them; asking again replaces them. Besides the two outer lines it
  draws the short ones through the latest lower highs and higher lows (dashed); a short line
  price has already closed through is marked "broken ↓ / ↑" as an early sign of a reversal. "Show trendlines" still turns on the
  automatic dashed Auto trend lines.
- **Voice from any screen**: with Always listening on, "Jarvis, open the gold 1 hour chart",
  "Jarvis, plot trendlines" or "Jarvis, why no trades today?" work on every screen, the
  full-screen chart included, not only on the Jarvis screen. Answers show in a card and are
  read aloud; a small pill shows the mic is on (✕ turns it off).

### Added (Jarvis opens charts and pages when asked)
- **Say or type "open BTC 7 minute chart full screen with trendlines"** and Jarvis opens it at
  once: bitcoin or gold, any chart timeframe (spoken "7 mins", "1 hour", "daily" work), full
  screen, and the Auto trend / zones / value area / order-block switches on or off. "Go to
  positions" (orders, news, history, journal, strategies, bot, risk, settings, dashboard)
  opens that page. Questions still go to Jarvis; commands need no AI and work while it is off.
  The Trade screen also opens on the timeframe in its address (`?res=15m`).

### Fixed (Jarvis speaks when always listening)
- **Always listening now speaks its answers.** Chrome and Edge only let a page speak after a
  click or key press since it opened; an answer to "Jarvis, …" on a page nobody had clicked
  stayed silent. The first click or key anywhere now unlocks the voice (a note says so until
  then, and a blocked reply says why); Chrome's habit of dropping speech after a needless
  cancel is avoided; more ways of writing "Jarvis" are recognised ("Javis", "Jarvish").

### Fixed (phone screens in the new looks)
- **Neural look: the kill switch is red again** and the Ask button readable (the look's glass
  tint covered coloured buttons); its phone tab labels fit (no wide letter spacing there).
- **The Jarvis ask box uses the app's font** (it fell back to a typewriter font) and a shorter
  hint, so it no longer wraps and cuts off on a phone.

### Changed (Jarvis: latest on top, Enter sends, always listening)
- **Behind the scenes shows the newest first**, so the latest step is at the top without
  scrolling.
- **Enter sends your question**; Shift+Enter adds a new line. Typing Hindi or Kannada with
  an on-screen keyboard that suggests words does not send by mistake.
- **Always listening (say "Jarvis, …")**: a new switch under the ask box. While the Jarvis
  page is open the mic stays on, and only what starts with "Jarvis" is acted on, so a TV or
  people nearby are ignored. "Jarvis" alone opens the mic for your question. Unclear phrases
  are dropped, the mic pauses while Jarvis answers, and the screen stays on. It cannot tell
  your voice from someone else's who says "Jarvis" (the browser does not allow that).

### Changed (Jarvis answers properly; nothing built twice; neutral themes)
- **Jarvis's answer no longer disappears.** The page only looked for your question among
  Jarvis's last 15 tasks; on a busy day its background thoughts pushed the question out and
  the answer box vanished ("no response"). Your last 5 questions now always stay on the page.
- **Better answers.** Jarvis now answers the question in its first sentence, then gives the
  facts behind it with numbers, instead of the fixed "What happened / What it means"
  report (kept for its own alerts). It is told to check the facts that decide the question
  before it concludes and to say what is missing rather than guess.
- **"Why no trades?"** Jarvis has a new tool for that question: kill switch, bot and
  strategies on or off, the autopilot book and its own decision log, trades opened, orders
  Risk refused, entries the guards blocked, strategy skips and idea alerts, in one look.
- **Nothing built twice.** When a Claude session (like this one) builds something from a
  Jarvis draft or the build list, its commit says so (`Jarvis-Change: #4`). Within 5 minutes
  the server marks that draft "already built (by a Claude session)" and ticks off the idea.
  If the draft had already been sent to Claude on GitHub, that issue is closed too. A built
  draft can't be sent again. Claude on GitHub also checks for this before it starts.
- **Four new looks** in the theme menu, each changing the whole look and feel, not only
  colours (fonts, corners, spacing, cards, shadows, motion):
  - **Neural**: a futuristic HUD. Dark glass panels on a faint grid, cyan glow on hover,
    corner brackets, monospace upper-case labels, square buttons.
  - **Soft**: rounded and calm. Big rounded cards raised with soft shadows, pill buttons
    that press in, rounded font, more space.
  - **Compact**: a flat, dense trading terminal. Small type, tight rows, monospace numbers,
    square corners, no shadows or animations, a slimmer menu.
  - **Paper**: editorial. Serif text and headings, a rule over each section, hairline
    tables, no shadows, warm paper.

### Changed (the backtest lab now pauses what it proved losing)
- A strategy the latest backtest run (last 30 days) judges **losing in both halves** of the
  period takes no new trades on that symbol: bot strategies, the idea paper trades and the
  autopilot's setups (its retest, false break, near miss, reversal, confluence, FRVP POC,
  pullback and counter-trend setups map to their lab rows). From your run #5 on BTC that
  pauses FRVP POC retest (-0.40R over 467 trades), the missed-idea strategies, Confluence
  30m and the autopilot's trend pullback; OB bands, MTF trend and OB zones keep trading.
- A later run that no longer says losing lifts the pause by itself. Skipped signals are
  still logged and scored (ask Jarvis "what did the guards save?"), so nothing stops being
  measured. The Lab panel says so.

### Added (bounce filter: no shorting a bounce in a downtrend; what the guards saved)
- From Jarvis's change #4: in a 4h downtrend, when BTC or gold has risen more than 1.5x the
  1h ATR from the last day's 15m low and the 15m lows keep rising, no strategy (bot, idea
  paper trades, strategies, autopilot) opens a new short until a 15m lower high forms (the
  bounce has ended). On 18-19 Dec, 16 of 17 BTC shorts were stopped out in such a bounce.
  The same rule works upside down in a 4h uptrend: after a drop of more than 1.5x the 1h ATR
  from the last day's 15m high with the 15m highs still falling, no new long until a 15m
  higher low forms (buy the pullback once it has turned, not while it is still falling).
- Every entry a guard blocks (bounce filter, side cooldown, reversal lock, news blackout,
  circuit breaker) is now recorded with its entry, stop and target, and checked against the
  candles afterwards: stop first = a loss saved, target first = a winner missed. Ask Jarvis
  "what did the guards save?" (its new guard_stats tool).

### Changed (Jarvis's build list of 19 Dec, all 7 ideas built)
- **R on every trade** (idea 1): every closed bot trade now stores its R, so the circuit
  breaker and the reviews count all losses (some idea and strategy trades had none; they are
  filled in by the upgrade).
- **Stops beyond the zone, with room** (ideas 2 and 7): retest and confluence stops now sit
  past the zone's far edge plus 0.2 ATR (30m), not at the level where price wicks through.
  A confluence idea needs the price inside a supply / demand zone (a value-area edge alone no
  longer makes one). Near misses are still alerted but no longer paper-traded (the lab still
  measures them). Idea paper trades move their stop to the entry at +0.8R (the lab too).
- **Sizing by risk, at most 1 % of equity** (idea 4): bot and idea paper trades are sized from
  the stop like live, instead of a fixed 1000 contracts (which made the risk swing between 2
  and 4 % of equity); strategies never risk more than 1 %. PAPER_CONTRACTS only caps a paper
  size now. The autopilot's "planned vs actual size" note was not a bug: it sizes by its own
  book's risk ($ per trade, Bot -> Autopilot), smaller than 1 % of equity on purpose.
- **Side cooldown** (idea 5): after 3 losing trades on the same side of a symbol within 6 h
  (any strategy, paper or live), that side waits 4 h.
- **Reversal lock** (idea 6): after a 30m "Trend reversal UP / DOWN" alert, trades the other
  way wait until a 1h candle closes back past the reversal's stop (it failed), or 24 h.
- **No chasing** (idea 3): the autopilot skips an entry when the price is already more than
  0.15 ATR (15m) away from the signal's price. Its log says why.

### Changed (Build next goes to Claude as one change)
- Jarvis → Needs you → Build next: tick the ideas you want and press **Send all to Claude as
  one change**. They become one drafted change in the Code tab (press Send to Claude there,
  with your code, as for any change). If that change is dropped or not made, the ideas come
  back on the list.
- "Built it" is now **I built it** (for something you built yourself; it only takes the idea
  off the list). **Show ideas taken off the list** shows done, dismissed and sent ideas and
  brings any of them back.
- The unused pull request from the cancelled GitHub run (tabs) was closed; the tabs were
  built directly.

### Added (the backtest lab tests the Confluence and missed-idea strategies too)
- "Backtest everything" now also tests Confluence (30m, 2R), Confluence STRONG and the four
  missed-idea strategies (near miss, trend reversal, retest, false break): 13 strategies per
  symbol instead of 7. They are tested the way the bot paper-trades them: the live alert code
  replayed over the history, each idea entered at its close with its stop and a 2R target,
  after fees. A run takes a few minutes longer.

### Added (talk to Jarvis in Hindi or Kannada, hands-free)
- Language picker under the ask box: English, हिन्दी, ಕನ್ನಡ. Jarvis listens in that language
  and answers in it (prices, symbols and R stay in digits; trading words like stop and target
  stay in English). Read-aloud uses the device's voice for that language; Hindi voices are
  common, a Kannada voice depends on the phone or computer, and without one the answer is
  shown on screen only (the page says so once).
- Hands-free conversation (on by default): after Jarvis reads an answer, the mic opens again
  by itself. Say "stop" (or बस / रुको, ಸಾಕು / ನಿಲ್ಲಿಸು), stay quiet, or tap the mic / core to
  end it. The choice and the language are remembered on the device.

### Changed (Jarvis page in tabs)
- The Jarvis page is split into tabs: Live, Activity, Needs you, Books, Lab and Code, so one
  section shows at a time instead of one long page. Needs you and Code show how many things
  wait for you; Live shows "!" when the kill switch is on. The ask box stays visible on every
  tab. The page remembers your tab, and links like /app/jarvis#lab open a tab directly.

### Fixed (CI on GitHub was red, so nothing could deploy with "CI must pass")
- The Kaggle notebook no longer fails the lint step (notebooks are excluded from it), and the
  iPhone-size browser test of order size tiers passes when it runs after the Android one.
  The local check now runs exactly what CI runs (lint of the whole repo, shellcheck,
  pip-audit, all three browser projects), and the ship checklist checks CI after each push.
- Security: dropped orjson (the JSON library). Every current release has four published
  memory-safety advisories with no fix yet; the platform now uses Python's own json through
  a small module with the same behaviour (engine/common/jsonx.py). No visible change.
- Backups: the nightly backup's "is Mattermost's database there?" check could fail at random
  and skip Mattermost's dump; fixed.

### Added (ask Jarvis for a code change: Claude writes it, CI tests it, you deploy it)
- Say "Jarvis, add ..." or "fix ...": Jarvis drafts the change (new Jarvis panel 13, "Code
  changes"; also posted to Mattermost). **Send to Claude** (your code) opens a GitHub issue;
  Claude Code writes the change on GitHub (new workflow `.github/workflows/claude.yml`) on a
  branch of its own; the server opens the pull request and CI runs every test. When they pass
  you see "tests passed" with the files changed; **Merge & deploy** (your code, type DEPLOY,
  optionally "when flat") merges exactly what was tested and deploys it after CI on main,
  with the usual health check and automatic roll back. Failed tests, a change Claude could
  not make and a failed deploy are said plainly; cancel any time before the merge.
- Jarvis can only draft: sending, merging and deploying are yours. Withdrawals, keys and
  production defaults are refused. The GitHub token is only on the API container.
- Claude on GitHub uses Opus 5.5 (set in .github/workflows/claude.yml).
- Faster Claude runs on GitHub: it checks as it goes (Python + web, and only the browser
  tests of the screens it changed) and leaves the full suite to CI on the pull request.
- One-time setup: docs/SERVER_RUNBOOK.md, "Jarvis deploy flow". Claude on GitHub can run on
  your Claude Max plan (`claude setup-token`) or an API key. Deploy brings migration 0047.

### Fixed (voice and the Jarvis screen)
- "Microphone blocked" when tapping Jarvis to talk: the server's own security header forbade
  the microphone on every page (Permissions-Policy microphone=()). The app's own pages may use
  it now; other sites still may not. The browser asks once; allow it.
- Jarvis -> Thoughts: two-line titles overlapped the line under them when the list was full;
  rows keep their height and the list scrolls.

### Added (Jarvis backtests every strategy by one command)
- Say or type "backtest all our strategies" to Jarvis, or press **Backtest everything** in the
  new Jarvis panel 12, "Backtest lab". It tests the four bot strategies (with their saved
  settings), the autopilot's pullback and counter-trend setups and FRVP POC retests on bitcoin
  and gold, over 2 years of Bybit history by default (up to 3; or Delta's own candles, up to a
  year). Each gets R per trade after fees, win rate, profit factor, drawdown, both halves of
  the period, and a verdict by fixed rules: promising (30+ trades, +0.10R, PF 1.3, both halves
  positive), not proven, too few trades, or losing.
- It runs in the background for a few minutes (one run at a time); the result is said aloud
  in the app, posted to Mattermost and shown as a table. Ask "what did the backtest find?"
  for it again. Places no orders and changes no settings. Deploy brings migration 0046.

### Added (years of Bybit history for backtests, checked against Delta)
- `bash scripts/server.sh bybit-load [SYMBOLS] [FROM]`: downloads Bybit's free public trade
  archive day by day (bitcoin since March 2020, XAUT gold since April 2025), turns it into
  1-minute candles and stores them as `BYBIT:BTCUSD` / `BYBIT:XAUTUSD`, kept apart from
  Delta's own candles (the chart, live agents and bot never see them). Resumable: run it again
  after a break and it loads only what is missing. All of bitcoin takes roughly 1-2 hours.
- `bash scripts/server.sh bybit-check [SYMBOLS] [DAYS]` (read-only): compares the stored Bybit
  candles with Delta's real (production) 1-minute candles over the last 30 days and says
  CLOSE or DIFFERENT. Checked on 2026-11-18 to 12-17: bitcoin within 0.006% of Delta
  (median), 15-minute moves correlation 0.9996; gold a steady 0.12% below Delta and within
  0.013% past that gap, correlation 0.996.
- Strategies -> backtest: new Prices choice "Bybit history (years)", with periods of 2 and 3
  years (BTC and gold only).
- `bash scripts/server.sh bybit-forget [SYMBOLS]` deletes it all (asks first). Personal
  backtesting only: Bybit's API terms forbid commercial use, so the data stays on the server.

### Added (check Tardis.dev data before using it)
- `bash scripts/server.sh tardis-check [day] [SYMBOLS]` (read-only): downloads Tardis.dev's
  Delta India trades for one UTC day, builds 1-minute candles and compares them minute by
  minute with Delta's own 1-minute candles (open / high / low / close within a tick, volume,
  missing minutes), then says ACCURATE or DIFFERENT. The 1st of each month is free on Tardis;
  other days need TARDIS_API_KEY. Tardis has Delta India only since 2026-10-29.

### Added (Jarvis trading, stages 2 and 3; Jarvis watches your own positions)
- Stage 2, "I'm ready": when Jarvis's paper record passes every readiness check, rules (not
  the model) put one card on the Jarvis screen and in Mattermost: "I'm ready to place real
  orders", with the record. Approve it (needs your code) or reject it; it asks again at most
  every 3 days.
- Stage 3, live: only after you turn its book live (the card, or the new Off / Paper / Live
  switch on the Jarvis screen; live needs a ready record and your code, more live risk needs
  your code, less never does). The tool is now `take_trade` (tier "trade"): paper, or when
  live an order intent (origin `jarvis`, market entry with its bracket stop and target)
  through Risk -> Execution, exactly like the autopilot's live desk. Small caps of its own
  ($2 a trade, 2 live trades a day by default, at most $50 / 10), never on a symbol with a
  position or a working entry, testnet unless the server is set to production. It follows
  its live trades (refused entry, the real fill, the bracket's exit), grades them in R, and
  goes back to paper by itself after 3 live losses in a row or -2R in a day.
- Your own positions: every position you open by hand (in the app, on Delta, from
  TradingView) gets a check from Jarvis (stop set? size, reward:risk, trend, key levels), and
  the watch gives a heads-up when one has no stop after 2 minutes, gets close to its stop
  (75 % of the way) or to its target (80 %). A card shows on every screen of the app and
  is read out loud with "Read answers aloud" on; the answers also go to Mattermost.
  JARVIS_POSITIONS=false turns it off. A new "Your positions: Jarvis watches" panel lists
  them with their stop and target.
- Migration 0045 (jarvis_book, proposal kind jarvis_live). API: PUT /jarvis/book,
  GET /jarvis/heads-up; GET /jarvis has `env`, `watching` and the book's mode and live record.
  Bench 28 cases.

### Added (Jarvis trading, stage 1: its own paper book)
- Jarvis now takes the setups it would stake money on in its OWN PAPER book (never real
  money; no order path exists): a strong key level holding or breaking, a pullback in the 4h
  trend, a pattern with evidence. It looks for them on chart-watch events and in the morning
  plan. Each trade: market entry at the last price, stop beyond the structure (0.1-5 %),
  target at least 1.2R, $5 risk (JARVIS_PAPER_RISK_USD), one open per symbol, 4 a day per
  symbol (JARVIS_PAPER_MAX_DAY), refused while its own circuit breaker is halted. The paper
  bot closes it at the stop or target with fees; R is recorded.
- Its record is judged by the autopilot's readiness checks (50+ trades, +0.10R a trade, PF
  1.3, both halves positive, drawdown <= 10R, last 20 positive). Its second opinions on other
  bots' trades are graded too (AGREE right on a win, DISAGREE right on a loss).
- Jarvis screen: "Its own paper book" panel (record, readiness checks, second-opinion score,
  by setup, open and recent trades with the reason). Tools `paper_trade`, `my_book`; bench
  27 cases. Its trades stay out of the Bot page's counts. Migration 0044 (jarvis_verdicts).
- Stages 2 and 3 followed in the next change (above).

### Added (Jarvis: neural view)
- "Neural view" panel on the Jarvis screen: its senses (you, trades, danger, chart watch,
  schedule) feed two layers of neurons into the core, which fires to its tools, memory and
  outputs (answer, changes, needs you). Every real step travels the network live as a pulse
  coloured by what it is (read, takes risk away, paper change, asks you, answer, lesson); the
  tool in use stays lit, busy tools grow; the last five steps are listed under it. Opens by
  replaying the latest steps; a portrait layout on phones; reduced motion turns pulses off.

### Added (Jarvis watches the charts and reviews every setup)
- Second opinion on every bot trade that opens (autopilot and strategies): Jarvis runs the
  pre-trade check, regime, circuit breaker and key levels and posts three lines to
  Mattermost (Verdict AGREE / CAUTION / DISAGREE, what proves it wrong, what to watch). On a
  LIVE trade it uses the deep model and takes risk away (pause the book, hold the setup)
  if the check says NO_GO; it never closes or places orders. `JARVIS_SETUP_REVIEW=false`
  turns it off.
- Chart watch, every minute, rules only (no AI cost until something happens): gold moving
  0.6% in 15 min (`JARVIS_GOLD_MOVE_PCT`; bitcoin keeps its 1% alert), the price inside a
  strong key level's zone (once per level per 6 h), and a regime zone change (hourly). Each
  wakes Jarvis (usual cooldown and daily budget) and its read is posted to Mattermost.
  `JARVIS_WATCH=false` turns it off.
- The Jarvis screen's Agents panel says what each service does (hover) and what wakes Jarvis.

### Added (Jarvis, phase 4: a trading desk, voice, a new core)
- A trading desk for Jarvis, adapted from claude-trading-skills (MIT, (c) 2026 TraderMonty;
  ideas and method only, computed on our own candles, funding and trades):
  - **Regime** per symbol (0-100: trend 35%, drawdown/volatility 25%, funding 20%,
    momentum 20%) -> Risk on / Neutral / Risk off; "needs more history" until there are
    ~220 daily closes (backfill 1d or 4h candles).
  - **Circuit breaker**: daily loss cap, 6R a week, 10R a month -> halted until the next
    day / Monday / the 1st; 3 losses in a row -> 12 h cooldown.
  - **Pre-trade check** (a checklist, never an order): stop side and distance, size against
    the book, revenge (a loss in the last 30 min), the circuit, the regime against the side.
  - **Coach**: a process review by setup, session, side and weekday (revenge entries,
    winners given back, losses past the stop, size creep) with rules for the next session.
  - **Playbooks**: scenario (base / bull / bear with triggers), second opinion, postmortem
    and daily check. The morning plan starts with the daily check, a loss runs the
    postmortem, a big move the scenario. Bench: 25 cases.
  - The Jarvis screen shows each symbol's regime bar and circuit state.
  - Gold was listed on Delta only weeks ago: the regime uses its mark-price history (months)
    when that goes back further than the traded candles (one series, never the two mixed).
  - Jarvis's `autopilot` tool now reports each book's closed trades today and over 7 days, so
    "how did the books do this week?" goes there, not to the coach (bench miss on the server).
- Voice: tap the core (or the mic) and speak; Jarvis answers on screen and reads it aloud
  (Indian English voice where the phone has one; "Read answers aloud" to turn it off). Uses
  the browser's own speech: Chrome on Android / desktop, Safari on iPhone. Needs HTTPS and
  microphone permission.
- A new animated core: tick ring, segmented rings, orbiting dots, a glowing orb, a voice wave
  while listening / speaking, colours by mood; larger and first on a phone.

### Added (Jarvis, phase 3: it changes paper settings with undo, asks you for the rest)
- Jarvis may now tune a PAPER autopilot book by the evidence (risk per trade, trades a day,
  daily loss cap; at most half / double per change; paper or off), hold one setup type off on
  a book for up to a week (e.g. gold pullbacks before London), and on a LIVE book only take
  risk away (lower values, back to paper, off). It never sets a book live.
- Every change is logged with the values before it: the Jarvis screen lists them (and the
  feed shows "undo" on each action) and one tap puts it back, if nothing changed it since.
  Undoing something that would add live risk asks for your authenticator code.
- "Needs you": what only you may do (go live, more risk on a live book, resume a paused live
  book) arrives as a card with the reason and evidence, on the screen and in Mattermost.
  Approve (your code for go-live / more risk; the usual readiness checks still apply) or
  reject; it expires in 24 h. Go-live is only proposed once the book passes readiness.
- "Build next": the ideas from its evening report, with evidence, on the screen; "Copy for
  Claude Code" (or `ta jarvis-ideas`) gives you a list to paste into a build session.
- The autopilot honours a setup hold (skips it, with the reason). Migration 0043.

### Added (Jarvis, phase 2: it learns from evidence, plans the day, answers in Mattermost)
- Patterns are now checked by code, not by opinion: when Jarvis saves a pattern it also says
  which trades it is about (symbol, setup, side, hours) and whether they should lose or win.
  Every night the trades closed since are counted; confidence moves with the evidence, a
  pattern that holds on 20+ trades at 70% becomes a rule, one that is wrong (under 30% on 10+)
  is retired. Rules lead every thought ("What you know"), and Jarvis says when it uses one.
- Morning plan (08:30 IST) and evening report (23:30 IST, ends with "Build next" ideas) are
  written by Jarvis and posted to Mattermost, with the night's learning check. Answers to
  Mattermost questions and any thought that acted are posted too.
- Mattermost: `/jarvis <question>` (or `/trend jarvis <question>`); `/jarvis` alone shows its
  status. New read tools: news (headlines + economic calendar) and my_day (what it did).
- Jarvis screen: each memory shows its test and how many trades agreed; plan / report times.
- `ta jarvis-bench`: 16 owner requests, checks Jarvis picks the right tool (a few cents).
- Migration 0042. Settings `JARVIS_PLAN_UTC` (03:00) and `JARVIS_REPORT_UTC` (18:00).

### Added (Jarvis, phase 1: the operator that watches, thinks, acts within limits and learns)
- New Jarvis screen (left rail): an animated core shows what it is doing (watching /
  thinking / acting / needs you); panels show the market and books, the agents, what it may
  do, its thoughts with their answers, and its memory; "Behind the scenes" streams every
  trigger, thought, tool call and action live, with the cost of each.
- It wakes on events, not a timer: a losing trade, any live close, a losing streak, danger
  (auto kill switch, liquidation risk, failed orders), an agent down, a big BTC move or major
  news. It reads what the platform knows (positions, trades, reviews, market journal, key
  levels, health), may pause an autopilot book for 1-24 h or turn the kill switch on, and
  remembers patterns and mistakes. It cannot place orders, go live or add risk.
- Ask it anything from the screen (Opus); steer a running thought, ask for the answer now,
  or cancel. Routine thoughts use Sonnet; $3 a day by default (JARVIS_DAILY_USD).
- New `jarvis` container (needs ANTHROPIC_API_KEY), migration 0041.

### Changed (Mattermost messages say clearly what they are about)
- Position messages (status, +1R, near stop / target, trend turned) start with LIVE TESTNET or
  LIVE REAL and show the account and who opened it (Autopilot, a bot strategy, or you). P&L
  shows once; R is explained ("profit ÷ the risk to the stop").
- Bot trade messages say LIVE or PAPER every time (live ones had no label).
- News: "Why it matters for BTC and gold" is now a plain sentence (e.g. "A central bank is
  moving interest rates ... BTC often falls on hikes and rises on cuts; gold usually likes
  cuts."), with the matched words underneath.

### Changed (market journal runs on Sonnet)
- The 15-minute market check-ins now use Claude Sonnet 5.5 (half the price of Opus per token).
  Trade reviews, the digest and /ask stay on Opus. Set `AI_CHECKIN_MODEL` to change it.

### Added (Autopilot: trend first, pullbacks, key levels learned from past prices)
- The Autopilot prefers trades with the 4h trend. New setup "Trend pullback": after a strong
  pullback (1.5+ ATR) into a strong key level or the 50-62% zone, it enters with the trend
  once a bar closes strongly back; it skips the trade when a strong level stands in the way.
- New setup "Counter-trend pullback": a strong candle against the trend breaking a strong
  level, aiming only at the next level. It trades only once the replay of the last 90 days
  shows it pays.
- Key levels are learned from the last 60 days of prices: swing highs / lows, how often each
  held or broke. Rebuilt every night, so the knowledge grows with the history. Bot ->
  Autopilot shows the nearest strong support / resistance and, per setup, its 90-day replay
  ("42 trades, +0.31R / trade, 48% won").
- A LIVE book now takes only setups that are proven (playbook on, or a paying replay); the
  rest keep learning in paper. Migration 0040.

### Added (market journal: the analyst is asked every 15 minutes and learns from its calls)
- New Journal -> Market tab. Every 15 minutes, for bitcoin and gold, the AI analyst answers the
  same questions (what the market is doing, the levels and where a good trade would be, what
  could go wrong, how the open trades are doing, what its last calls taught it) and makes one
  call: up / down / range with a target, an invalidation level and a time window.
- Each call is checked against the price when its window ends: HIT, MISSED or RAN OUT OF TIME.
  The scorecard (hit rate, with / against the 4h trend, by confidence, and its weak spot) goes
  back into the next check-in, into the daily "What to improve" digest and into `/ask`.
- "Ask now" per symbol; a change of view at medium or high confidence is posted. Gold is
  skipped while its market is shut. It never trades on its own calls.
- Migration 0039. Runs in the existing `reviewer` container (needs ANTHROPIC_API_KEY). About
  96 check-ins a day per symbol: `AI_CHECKIN_MINUTES`, `AI_CHECKIN_MODEL` and
  `AI_CHECKIN_DAILY_LIMIT` (200) control the cost.

### Added (Autopilot can trade live, once you turn it on)
- Bot -> Autopilot: each book has a LIVE button next to OFF / PAPER. It stays disabled until
  the book's paper record passes every readiness check; then it asks you to confirm and for
  your code. A live book places real orders by itself: a market entry with Delta's bracket
  stop-loss and take-profit at the designed SL / TP, moves the stop on Delta for break-even,
  trailing and the trend lock, and closes at market for the time stop or the trend cut. Every
  order goes through Risk like any other (limits, kill switch, testnet / production setting).
- It only opens when the symbol has no position or working entry order of yours, and never
  with the kill switch on. Raising the risk of a live book needs your code; lowering it or
  turning it off does not. Four losses in a row put a live book back to paper (critical alert).
- The book shows a "Live record", an open live trade shows LIVE (or "waiting for the fill"),
  and a refused entry is posted with Risk's reason. Migration 0038.

### Added (every trade analysed: run -> analyse -> get better)
- New agent `reviewer` (own container, no Delta keys, read-only): every trade, live or paper
  (strategies and autopilot), gets an AI review when it opens and when it closes: a grade
  (A-D), a one-line verdict, why it worked or failed, one concrete improvement and tags.
  Reviews of live and autopilot trades are also posted to Mattermost. At most 60 a day.
- In the journal (Real trades and Paper trades), each trade now shows its "AI analysis" (at
  entry, at exit), with "Analyse now" / "Re-analyse" and "Ask about this trade"; the answers
  stay on the trade.
- New Journal -> Analysis tab: "What to improve" (a daily digest of the last 7 days of
  reviews: up to 3 changes with the evidence, and what to keep), the week's tally (grades,
  what the reviews found and what it cost in R), "Ask the analyst", and the latest analysis.
- Mattermost `/ask` answers are now kept in Journal -> Analysis; `/ask trade <key> <question>`
  asks about one trade and keeps the answer on it. `/ask` also sees the latest reviews and
  digest, so it can answer "what is going wrong?".
- Migration 0037 (trade_reviews, improvement_digests). Needs ANTHROPIC_API_KEY on the server
  (the same key as /ask); without it the reviews are off and the app says so.

### Added (how Claude works on this repo)
- Playbooks for Claude sessions in `.claude/skills/`: ship (definition of done), screenshot,
  autopilot. `bash scripts/check.sh [python|web|all|e2e]` runs every check in order.

### Added (Autopilot follows the trend and says what each trade taught)
- The 4h trend is checked every cycle: no long against a down trend, no short against an up
  trend, no trade without a clear trend (reversal setups excepted). When the trend turns
  against an open trade it is cut while losing, or its stop is moved to lock half the gain
  while winning. Each trend change is posted ("BTCUSD 4h trend turned down: shorts only").
- A lesson on every closed autopilot trade (why it worked or failed), stored in
  `bot_trades.lesson` (migration 0036), shown under "Why out" in the journal and in the alert.

### Added (Autopilot: BTC and gold paper-traded by themselves, learning from the journal)
- New agent `autopilot` (own container, no keys, paper only): one book per symbol, BTCUSD
  and XAUTUSD kept apart (own caps, exits, record). It takes the newest fresh idea (OB zone
  idea, retest, false break, confluence, FRVP POC, near miss, reversal), designs the
  stop-loss beyond the setup's structure (at least 0.8 ATR and the symbol's minimum %, no
  trade above its maximum %), then cuts losers (break-even at +1R, time stop, 4h trend
  turning against a losing trade, -3R daily cap, 12 h pause after 4 losses in a row) and lets
  winners run (trailing 1.5 ATR from +1.5R, target 3R BTC / 2.5R gold). Gold takes no new
  trade while the gold market is closed.
- Journal on every autopilot trade: why in (setup, its reason, 4h trend, session, ATR), stop
  design (structure / ATR floor / % floor, %, ATR), stop moves, why out, best / worst move
  (MFE / MAE) and the result in R after fees. Its decisions, skips included, with reasons.
- Nightly review (00:15 IST; `bash scripts/server.sh autopilot-review` / `ta autopilot-review`
  now): drops setup types that lose (after 20 trades), re-tests the exits on its own trades
  (changed only with 30+ trades and a gain in both halves), readiness-for-live checks; summary
  to Mattermost. Going live is not built: it will need your step-up and go through Risk ->
  Execution (PLAN §4.9).
- Bot -> Autopilot tab: a card per symbol (on / off, today, record, risk, stop rules, exits,
  open trade, readiness checks, decisions), the playbook, the journal (why in / why out).
- Migration 0035 (journal columns on bot_trades, autopilot_books / _playbook / _reviews).
- Distances in each symbol's own units (owner's scale: 1000 on BTC is like 10000 on gold):
  BTCUSD in points ($1), XAUTUSD in pips ($0.01). The stop band, the open trade's SL / TP,
  the journal's stop design and the decisions show them next to the %.

### Fixed (bot numbers)
- The bot's "today" (trades and PnL, also the daily cap), all-time totals, open trades and the
  Dashboard bot card counted the idea types' and the autopilot's paper trades as the bot's own.

### Added (FRVP POC retest: a new idea type, paper-traded and backtestable)
- The chart's FRVP 1 (volume profile of the last big swing) is now computed on the server.
  With the 4h trend, a 7m candle that pulls back to its POC and rejects it is an idea: a
  Mattermost / app alert ("FRVP POC BUY BTCUSD: retest of the POC ... held at ..."), an amber
  "POC BUY / SELL" chart marker, the order card's signal ("Buy at FRVP POC", Use it fills SL
  and TP), and its own row in Bot -> Ideas, paper-traded as `frvp_poc` (migration 0034, 2R).
- The FRVP POC counts as a confluence level, like the value area's POC.
- `bash scripts/server.sh frvp-backtest [days]` (`ta frvp-backtest`): the idea backtested on
  the server's real BTC and ETH candles with fees, four exit variants, both halves of the
  period. Read-only. Tested (engine/tests/unit/test_frvp.py, web marker tests).

### Added (Bot -> Ideas tab: one place for every idea type)
- "Missed ideas" and the short-lived "Confluence" tab are one **Ideas** tab: the scoreboard by
  idea type on top; then each type (Confluence, Confluence STRONG, near miss, reversal,
  retest, false break) with what it is, its paper results and OFF / PAPER; then the recent
  ideas (14 days) with a type filter: side, symbol, 4h trend, score (★ STRONG), entry / stop /
  2R and how its paper trade did (open, target hit, stopped, in R). The idea types have no
  strategy runner, so the Strategies tab never listed them. `GET /bot/ideas[?type=]`, tested.

### Fixed (Mattermost buttons, partial close, deploy history)
- Mattermost "SL -> breakeven" is checked when pressed, not when the alert was sent: it moves
  the stop-loss order open now (an edited stop gets a new id), at the entry on the tick grid
  (rounded toward profit), and says in plain words when it can't (position closed, no stop,
  stop already at the entry, price back at the entry so the exchange would refuse it).
- Mattermost cards no longer show the button data (`mm_actions: [...]`) and `title:` as text.
- Close 50% of 1 contract closed the whole position (rounded up to the 1-contract minimum).
  A partial close that would close everything is now refused with the reason (API,
  Mattermost and Execution); Close 50% is disabled at 1 contract on the chart and Quick Trade,
  and the +1.5R alert drops its Close 50% button for 1 contract.
- Settings -> Deployments -> History: an update made outside the Deploy button (`ta update`,
  a git pull) is recorded by the deployer's next check, once, "by terminal" (it was missing,
  so the list stopped at the last Deploy-button run). Each entry is stacked (when, commits,
  then result, who, Log), so the list fits its narrow card.

### Changed (trading band: alerts folded into the levels)
- The separate "Price alerts" section is gone: alerts are one line under the nearest levels
  (🔔, the active alerts with ×, a small "alert at…" box and +); 🔔 on a level still sets one.
  The freed width lets Ideas show from 1500px wide (was 1700px).
- Ideas: the "with trend" tag reads "matches 4h trend" (hover explains it); Use has a tooltip.

### Added (trading band: Ideas)
- An "Ideas" section beside the nearest levels (wide screens, 1700px+, and the phone sheet):
  a long (stop at the nearest support, take-profit at the first resistance paying 1.5R, else
  the nearest) and a short the other way round, each with its reward / risk (★ the better
  one, "with trend" when it agrees with the 4h trend); the newest OB-zone signal of the last
  two hours with its stop and 2R target. Use opens the order sheet with that stop-loss and
  take-profit; nothing is sent until hold-to-confirm, and every order still goes Risk ->
  Execution. `levelIdeas` / `freshSignal` in web/src/levels.ts, tested.

### Changed (trading band: position and nearest levels)
- Position is laid out in two columns: side, size and entry over the live PnL on the left,
  the stop-loss and take-profit (price and $) on the right, the buttons under both.
- Nearest levels are two short vertical lists, "↑ Above · resistance" and "↓ Below · support",
  nearest first: name, price and distance in points (hover a heading for what it means; hover
  a row for SL / TP / 🔔).

### Changed (more room for the candles on phones)
- Phones: smaller price-scale text, EMA tags show just the length (150, 50, 20, 13) and the RSI
  pane drops its "RSI 14" / "overbought" / "oversold" words (the lines and values stay), so
  the price scale and its tags take less of the width. The docked line at the bottom is
  smaller and starts at the symbol (it was cut off on the left).

### Changed (multi-chart on phones, like an exchange app)
- Phones: one chart (the layout tabs are hidden: side by side does not fit), the icon rail on
  the left instead of the control rows and the card title, ƒx opens the settings over the top
  of the chart. The trading band is docked at the bottom: one line (symbol, price, position
  and its PnL) with big Short / Long buttons that open the order sheet; a tap on the line opens
  the whole band as a sheet (sections stacked, level buttons always shown).
- Rail tooltips show for a mouse or the keyboard only (a tap no longer leaves one behind).
- Fixed: ƒx in a multi-chart panel spilled the settings over the chart instead of a column.

### Changed (multi-chart icon rails, home link, clearer trading band)
- Multi-chart panels (wide screens) have the icon rail instead of their control rows: symbol
  and timeframe menus, tools, layers, ƒx for indicators & settings, theme, ⤢ full screen. A
  short panel scrolls its rail. Rail menus open on hover or a click (a click no longer closes
  a menu the hover just opened).
- Pages in a window of their own (full-screen chart, multi-chart) show the TradeArena logo
  and name at the top left, a link home to the dashboard.
- Trading band: a heading per section (Position, New order, Daily loss limit, Nearest levels,
  Price alerts). "Daily loss limit" says "$X left of $Y" with a "set on Risk ↗" link (the
  Risk page's max daily loss $ / %); "Closed today" (a count, not a limit) replaces "Trades
  today". Level chips show name, price and points away ($ at the order size on hover); their
  SL / TP / 🔔 buttons show on hover.

### Added (paper-trading journal)
- Journal has two tabs: Real trades (as before) and **Paper trades** (`/journal/paper`): every
  simulated trade of the bot and the strategies that filled, with filters (strategy, symbol,
  period). Stats: net, win rate (won / lost / open), profit factor, expectancy per trade,
  average R, average win / loss, max drawdown, longest win / loss streaks. An equity curve of
  the running total, a by-strategy table (click a name to filter) and long vs short, and the
  trade list (result TP / SL / trail, R, PnL, time held). A row opens its size, stop-loss /
  TP, risk, setup and notes (note, tags, 1-5 stars, saved as `paper:<id>`).
- API `GET /journal/paper` (R = PnL ÷ risk; refused ideas and expired limit entries left out);
  `PUT /journal/{key}/note` takes `paper:<id>` keys. `web/src/paperStats.ts` with tests. The
  e2e server seeds sample paper trades with `E2E_SEED_PAPER=n`.

### Changed (trading panel is a band across the top; collapsible; on the multi-chart)
- The full screen's trading panel is now one band under the top line (position | order |
  daily limits | nearest levels above and below | alerts), so the chart takes the full width.
  ▴ collapses it to one line (symbol, price, position and its PnL, realized today, loss left);
  a click opens it again (remembered).
- The multi-chart window has the same band over the charts, collapsed by default; with
  several symbols on the panels it has a symbol picker.

### Added (full-screen chart: icon rail and trading panel)
- Wide full screen is three columns under the top line. Left: an icon rail like a charting
  app's toolbar, with short forms and the full name in a tooltip on hover. It holds the
  symbol and timeframe (menus fly out on hover or a click), the drawing tools and colour, the
  layers (T Trades, Sg Signals, I Ideas, Z Zones, VA Value area, F FRVP, AT Auto trend,
  D Drawings, Tb Table, L Labels, ? Guide), ƒx (opens the indicators & settings column,
  remembered), theme and Multi-chart. Middle: the chart at full height. Right: the trading panel.
- Trading panel (`ChartOrderCard`): the position as before, then the order with **size by
  risk $** (lots = risk $ / (stop-loss points × contract value), at least 1; Lots / Risk $
  remembered), **daily limits** ("Loss left today $X of $Y" with a bar, orange when under a
  quarter is left; trades today, won / lost; Risk's own rule: day-start equity minus equity
  now, cap = daily_loss_pct of day-start equity or max_daily_loss), **nearest levels** (FRVP
  POCs and yellow gaps, supply / demand zones, a broken zone counted as its flipped side,
  VAH / VA POC / VAL; the 4 nearest above and below with the distance in points and in $ for
  the order size; SL / TP use a level's distance for the order's stop-loss / take-profit,
  🔔 sets an alert there) and **price alerts** (add at a price, list, delete; fired ones show
  for a day).
- Keyboard on the full screen: B opens a LONG, S a SHORT, Esc closes the order sheet.
- Price alerts backend: migration 0033 (`price_alerts`), `GET/POST/DELETE /price-alerts`
  (audited, no step-up: no order), and the alert agent checks every 5 s and sends a crossed
  level once (important: Mattermost, Web Push, ntfy).
- `web/src/levels.ts` (levels, nearest, lots for risk, daily loss) with tests; e2e for the
  rail, risk sizing, daily limits and alerts. Charts.tsx was reformatted with Prettier.

### Fixed (SL -> breakeven while the trade is under water)
- Delta refused it with `immediate_execution_stop_order`: a stop at the entry would trigger at
  once when price is below the entry (long) / above it (short). The button (order card, Quick
  Trade) is now enabled only once price is past the entry on the winning side, with a hint
  saying so, and that error reads in plain words.

### Fixed (order action messages hid the exchange's error)
- Close / SL -> breakeven / leverage messages (order card, Quick Trade) now show the
  exchange's error after "failed", not only Risk's reason after "rejected".
- `server.sh errors` / `ta errors` (new, read-only): recent refused / failed order actions with
  the reason, and the open stop-loss / take-profit orders with their sizes.

### Changed (order card no longer shrinks the chart)
- The full-screen order card is a short strip beside the controls (position | new order,
  470-560 px wide, about 120 px tall), so the chart starts where it did without it; today's
  PnL (realized, open, total) moved into the top line between "← Trade" and the price.

### Added (order card on the full-screen chart)
- Full screen, wide screens (not phones, not with the controls hidden): an order card at the
  top right (`web/src/components/ChartOrderCard.tsx`). PnL: today realized (`/pnl?period=day`),
  open PnL (all positions, this symbol at the live mark) and today's total. The symbol's
  position: side, lots, entry, live PnL (and % of margin), its stop-loss / take-profit with
  what each makes or loses, Close 50% / Close / SL -> breakeven. A size stepper (starts at the
  Risk page default) with the stop-loss / take-profit points and $ for that size, then LONG /
  SHORT: they open the Quick Trade order sheet (preview, Risk's refusal fixes, hold to confirm)
  as a panel on the right; orders go Risk -> Execution with the bracket attached.

### Fixed
- The clock showed on phones again after the 12 h clock change (a later CSS rule overrode the
  phone one).

### Changed (3 FRVPs; broken swings dropped)
- The automatic FRVP chain is FRVP 1 (the last big swing) plus the 2 nearest earlier swings
  (`SWING_CHAIN` = 2), and a swing price has gone past since (a lower low after a swing low, a
  higher high after a swing high) is skipped: its profile only repeated the others (e.g. an
  11 Dec low between the 9 Dec and 13 Dec highs once the 16 Dec low went under it).

### Added (`ta`: server commands from the phone)
- `infra/vps/ta.sh`, installed by `provision.sh` as `/usr/local/bin/ta`: `ta` alone is a
  numbered menu (status, logs, strategies, report, deployer, update, backup, host, kill; the
  kill item asks y/N against a mis-tap), `ta <command>` runs one. Runs `scripts/server.sh` as
  the tradearena user from root or tradearena; `ta host` shows disk / memory / load.
  Runbook §9 "From the phone (Termius)": a phone key, the host and snippets.

### Changed (FRVP chain on 30m swings, nearest first; 12 h clock)
- The automatic FRVP (last big swing and FRVP 2, 3, ...) finds its swings on 30m candles on
  every timeframe (a 2h chart showed FRVP 2 from a swing a month back). Each earlier swing is
  the nearest one: before a low, the highest swing high of the 5 days before it (where the
  leg down started); before a high, the lowest swing low. A swing must be the highest high
  (lowest low) within 6 h either side, so the edge of the look-back never counts.
- Clock: 12 h with AM / PM, a little bigger, in a pill. Full screen: the price moved to the
  right, next to the clock.

### Added (FRVP chain: one per broken swing, named FRVP 1, 2, ...)
- The automatic FRVP no longer drops the swing it leaves behind: every time a big swing
  breaks (price comes back 61.8 % of the leg, and at least half the last 3 days' range), the
  swing it turned at keeps its own FRVP, running on to the latest candle. The last big swing
  plus the 3 swings before it are drawn (`SWING_CHAIN` in `web/src/indicator/frvp.ts`;
  `swingPivots` is the zigzag, `swingChain` the list).
- Every FRVP on the chart is named: FRVP 1 = the last big swing, FRVP 2, 3, ... the earlier
  swings (newest first), then hand-drawn ones. The name is on the range's header (with the
  swing's high / low and day), its POC label and each of its yellow gap boxes. Clicking any of
  the automatic ones selects the automatic FRVP (Delete removes the whole chain).

### Added (full-screen chart: price, clock, back to Trade)
- The full-screen chart's top line: ← Trade (back to the app; phones had no way back), the
  live price with its 24 h change / high / low, and the date and time. It stays with the
  controls hidden (☰), and the ☰ / Hide button moved into it.
- Date and time at the top right of the app. Not on phones (upright or sideways), which show
  the time themselves.

### Changed (server.sh backfill commands)
- `scripts/server.sh backfill` now loads trade candles first (40 days for 1m/5m, full range for
  higher resolutions), then mark candles (365-day range by default). This ensures the chart shows
  data correctly: trade candles (BTCUSD) are limited by Delta's REST API (~43 days for 1m/5m on
  high-volume symbols), while mark candles (MARK:BTCUSD) have full 365-day history.
- `scripts/server.sh backfill-flow` now fetches trade candles (40 days for 1m/5m), then mark candles
  (full range), then funding/OI history (5m resolution). Default changed from 180 to 365 days.
  Change made by vijaypaul to fix chart display (trade candles were showing 0 for 1m resolution
  due to API limit).

### Fixed (argparse Python 3.15 compatibility)
- Fixed two argparse help strings in `engine/scripts/backtest_mtf.py` that contained `%` characters
  causing `ValueError: badly formed help string` on Python 3.15:
  - Line 68: "out-of-sample share" → "out-of-sample share (default 0.33)"
  - Line 67: "risk per trade, % of equity" → "risk per trade (percent of equity)"

### Added (tracking the idea types; why a strategy isn't trading)
- Leaderboard: "By strategy | By idea type" switch (the paper-traded idea types,
  `missed_*` / `confluence*`, have their own board) and readable strategy names (it showed
  raw names such as mtf_trend). Bot page: a "Missed ideas" tab with that board and how the
  types are measured.
- `bash scripts/server.sh strategies` (read-only): each strategy's state / paused, its last
  runner event (e.g. a skip with the reason, such as too little 1m history) and the open
  bot / strategy trades.

### Added (every idea type paper-traded and measured; STRONG confluence tier)
- Migration 0032: six paper strategies, one per idea type: `confluence`, `confluence_strong`,
  `missed_near`, `missed_reversal`, `missed_retest`, `missed_failed`. When an idea alert
  fires, the setups agent records a paper trade for its type (entry the alert's close, its
  stop, 2R target; one open per type and symbol; the news blackout applies); the bot closes it
  on 1m candles with fees. Results per type in the leaderboard, the daily / weekly / monthly
  reports and `/ask paper`. Paper only: these never send orders.
- STRONG confluence: 8 of 8, or 7 of 8 with an OB idea or a retest on the same side within
  2 h: "STRONG PROBABLE BUY / SELL" title and a 🚨 card.

### Added (confluence ideas: probable BUY / SELL from all the chart's indicators)
- engine/analysis/confluence.py: on every closed 30m candle, a checklist for a buy and for a
  sell: 4h trend (x2), 30m EMAs 20 / 50, 30m structure (higher low / lower high), location
  (required: demand / supply zone, the HL / LH auto trend line, VAL / VAH, the POC), a
  rejection candle (required: the idea's colour, closing in its outer 40 %), RSI room, inside
  the 3-day value area. Probable BUY / SELL at 6 of 8 or more; entry the close, stop just
  beyond the candle / level (0.3 % to 1.5 %, wider skipped), 2R / 4R; one per side per 2 h.
- `signal.confluence` (important: push, pop-up; missed-ideas channel): the card lists every
  check with its detail. Chart: "★ BUY / SELL 45,400 (7/8)" markers with the levels.
- Last 3 days of testnet data (4h trend set to down by hand: too little history for the EMA
  200): 10 sells, 4 reached 2R first, 6 stopped (+2R); both 8/8 won. A tiny sample: ideas,
  not an edge.
- `/ask` explains the ideas: the AI analyst's snapshot now holds the last day's idea alerts
  (kind, title, entry / stop / targets, why, the checklist and the guide row) and its
  instructions describe every kind, so "/ask why the last sell idea?" gets an explanation
  from the alert's own checks plus price since then. Read-only as before.

### Fixed / added (auto trend lines drawn like by hand; minor lines on lower timeframes)
- The auto lines were anchored on two nearby small swings (steep, meaningless rays). Now:
  upper from the highest high of the last 5 days (30m) through the newest lower high at
  least 3 h later that no 30m close has crossed (0.15 % allowance); lower from the lowest low
  through the newest higher low. If none, the line touching the later highs / lows from
  outside. A breakout re-anchors it.
- Every timeframe draws its own lines automatically (the same rule on the chart's own
  candles, last 200), labelled with the timeframe: below 30m as cyan "minor" lines with the
  30m ones ("LH 5m"); above 30m in blue in place of the 30m ones ("LH 4h").

### Changed (automatic FRVP anchor: the last big swing)
- The live FRVP now finds the last big swing by itself instead of yesterday's high -> today's
  low: between the highest high and the lowest low of the last 3 days (30m), in the order they
  came; once price comes back 61.8 % or more of that leg, the move since its end is the new
  leg (a reversal), less is a pullback and the profile stays. A new extreme extends it live.
  On 15 Dec: 48,721 (13 Dec 10:30 IST) -> 43,494 (15 Dec 12:40 IST), steady through the
  afternoon bounce (50 %). Existing live FRVPs switch over by themselves.

### Changed (every Mattermost trading card says where it comes from)
- Setup cards: "SETUP · SHORT BTCUSD · Pullback setups (3m EMA)".
- OB / near-miss / reversal / retest / zone-break / false-break cards: a ":mag: Source:" line
  (OB zones strategy rules on the 7m chart; 30m OB zones the strategy skipped; 30m market
  structure; 30m supply / demand zones; the retest of a ...).
- "Paused until tomorrow" (circuit breaker) names the strategy by its display name.

### Added (gold: XAUTUSD)
- XAUTUSD (Tether Gold perpetual on Delta India: 0.001 XAUT a contract, tick 0.01, maker /
  taker 0.01 %; checked on the India testnet API) in the default MD_SYMBOLS and
  .env.example: recorded, charted, tradeable by hand (Risk limits apply). The bot and the OB
  alerts stay on TRADE_SYMBOLS.
- `bash scripts/server.sh backfill SYMBOLS [days]`: a symbol's 1m / 5m / 1h candle history
  (default 90 days), e.g. after adding it to MD_SYMBOLS.

### Fixed (charts on phones)
- The "Show:" chips wrap on phones (they were a sideways scroll: only the first five showed).
- Candles readable on a phone: a chart opens (and "Fit" goes back) to about 7 px a candle
  (~55 candles on a phone, up to 150 on a computer); they were 150 everywhere, under 3 px
  each on a phone, so bodies looked like hairlines.
- Zooming out stops at 2 px a candle (minBarSpacing), so candles never turn into lines.

### Fixed (bot trade cards in Mattermost)
- Bot open / close cards name the strategy every time (the pullback bot's trades had no name:
  "Pullback setups (3m EMA)") and are a table: entry, stop-loss, take-profit, exit with the
  points from entry, then the result, PnL (₹ too), fees and how long it was held. They were
  the raw key / value list ("title:", "Pnl", "Exit"...).
- Strategy display names in one place (engine/strategies/registry.py STRATEGY_NAMES).

### Added (zone and reversal scenarios as Mattermost signals)
- Every OB signal card carries its row of the guide (":ledger: Guide (zones|reversal): trend
  · zone · move -> what it means -> what to do"); the tables live in
  engine/analysis/obsignals.py (ZONE_GUIDE, REVERSAL_GUIDE) and the chart's "? Guide".
- `signal.zone` (info, violet, missed-ideas channel): a 7m candle closed through a 30m
  supply / demand zone; the zone flips. No levels on the card: the retest decides. Once per
  zone. Last 5 days of testnet data: one (14 Dec 07:16 IST, demand 47,389-48,026 broken at
  47,310, before the drop to 43,700).
- Retests now also follow zone breaks (a broken supply retested from above that holds ->
  PROBABLE BUY; a broken demand retested from below and rejected -> PROBABLE SELL).
- `signal.failed` (important; missed-ideas channel; pop-up): a trend reversal whose broken
  level gives way again (a close back through it within 24 h): a false break, the old trend
  goes on; entry the close, stop 0.2 % beyond the level, 2R / 4R.
- Chart: "ZONE BROKEN -> now demand / supply" and "FALSE BREAK BUY / SELL" markers; the
  "? Guide" panel also shows the reversal table.

### Changed (FRVP gap boxes; zones guide)
- FRVP yellow gap boxes: a thin row is now under 35 % of the average row (was 20 %), a box
  needs 3 thin rows (one thicker row inside doesn't split it) and widens over the light rows
  around it (under 60 %); range edges count. On 15 Dec: 45,686-46,460 (was 45,815-46,202)
  and a second box 44,848-45,106.
- "? Guide" chip: the zones cheat sheet, 8 cases (down / up trend x supply / demand x
  rejected / closed through) with what it means and what to do; the Zones note is shorter.

### Changed (chart: Labels chip, one FRVP again, one note at a time)
- "Labels" chip: hides the text tags (VAH / POC / VAL and EMA names on the price axis, the
  FRVP's POC and title, zone and trend-line names); the lines stay.
- The second live FRVP (today's low -> now) is removed: one FRVP, yesterday's high -> today's
  low.
- Chip notes replace each other instead of stacking (toast with a key).

### Fixed (pullback setups: READY was missed)
- READY was judged on the newest 1m candle while it was still forming: it flickered across
  the EMA for seconds and, with the bot checking once a minute, setups often never turned
  READY ("not READY yet") and the bot did not trade them. Now READY needs a CLOSED trigger
  candle back across the 3m EMA (after the zone was touched) with price still on that side,
  and it lasts that candle's whole life, so the every-minute check sees it. The trigger
  candle is 3m by default: Bot page -> Strategy -> "Trigger candle (minutes)", 1 to 5.
- A READY setup keeps one id per trigger candle: the bot takes it once.

### Added (retests of missed ideas: probable BUY / SELL)
- `signal.retest` (important: phone push, app pop-up; missed-ideas channel; green / red card):
  after a missed idea (a near miss from a zone, or a trend reversal) price moves away from the
  level, comes back to it, and a 7m candle closes back on the idea's side in the idea's colour
  (green for a buy, red for a sell). The level: the order-block zone, or the broken swing
  level (within 0.1 %). Cancelled by a close through the far side first. Any time within 24 h
  of the idea, checked at every 7m close; once per idea. Stop just beyond the retest's low /
  high (at least 0.3 % away), 2R / 4R targets. The card says which idea it confirms and
  whether it is with the 4h trend.
- Chart: a bold "PROBABLE BUY / SELL … (retest)" marker, with entry / stop / target lines.
- The OB alert check reads a day back (a retest can come up to 24 h after its idea); only
  fresh signals are sent.

### Added (trend-reversal alerts; zones chip; chip notes)
- Trend-reversal ideas (`signal.reversal`, blue card, info level, missed-ideas channel): a
  30m change of character. In a downtrend (the last two confirmed swing highs and lows both
  lower; a swing beats 4 candles before it, 2 after) a 30m close above the last lower high
  = possible reversal up; in an uptrend a close below the last higher low = possible reversal
  down. Entry the close, stop beyond the extreme since that swing, 2R / 4R; once per swing.
  The card says whether it is with or against the 4h trend. Last 5 days of testnet data: two
  (14 Dec 05:00 IST sell at 47,577 before the drop to 43,700; 13 Dec 10:30 buy).
- Chart: blue "REVERSAL ↑ BUY? / ↓ SELL?" markers (with the Ideas chip).
- "Zones" chip: the supply / demand order-block zones on their own switch, each labelled on
  the chart (Demand zone, Supply zone, Broken demand → now supply, Broken supply → now
  demand).
- Every "Show:" chip explains itself: on hover, and as a note when switched on (what it
  shows and where to look for a buy or a sell, by trend).

### Changed (chart look)
- Both live FRVP boxes in the same colour (the bounce box takes the first box's colour).
- Auto trend lines a little thicker (2.5 px).
- Full-screen chart: a Theme picker in its controls (it has no app menu); same setting as the
  app's.

### Changed (faster timeframe switch; one value area; second live FRVP)
- Built timeframes (3m, 7m, 30m, 4h, 1d...) are aggregated in the database (same bars as
  before, checked against the old code on random data): ~3 000 rows instead of up to 21 000.
- /market/candles is sent gzipped when the browser accepts it (~300 KB -> ~50 KB per load).
- The chart remembers the last candles of up to 12 timeframes: switching back draws at once
  while the fresh candles load.
- One value area on the chart: the 3-day one the strategies use. The FRVP no longer draws
  its own VAH / VAL lines (its volume bars, POC and gaps stay).
- Second live FRVP (purple): today's low -> now, shown once price is 0.75 % up from the low
  (the bounce after a dip). On with the FRVP chip.

### Fixed / changed (chart: trend lines on every timeframe, readable trades)
- Fixed: lines whose points fall between two candles (a 30m swing on a 7m chart, or a drawing
  made on another timeframe) were drawn at the left edge: the chart library answers 0 for a
  position between bars, so positions are now interpolated. The auto trend line was missing
  on 7m because of this.
- Auto trend: two blue dashed lines, one above price through the two newest 30m swing highs
  (labelled "LH trend line" when the highs fall, "HH" when they rise) and one below through
  the two newest swing lows ("HL" rising / "LL" falling); swings confirmed 1 hour later
  (4 candles before, 2 after); each the newest pair no 30m close has broken. Drawn as rays
  to the price axis, so they stay visible when zoomed out.
- Trades on the chart: a thicker dashed line from the entry price to the exit price, solid
  dots at both, and the net result in a bold coloured label at the exit (it was a small
  marker text above the bar).

### Changed (chart: one-tap layers, readable on every timeframe)
- "Show:" chips above the chart switch layers at a tap, remembered per device: Trades,
  Signals (the indicator's TP / L / S markers; off by default, they cluttered the chart),
  Ideas, Value area, FRVP, Auto trend, Drawings (your own), Table (the indicator's MA table;
  off by default, the probability line stays).
- Every timeframe opens on the last 150 candles; "Fit" goes back there with the price scale
  fitted. Zoomed out past 250 candles, markers keep their shape but drop their text.
- Auto trend lines come from 30m candles on every timeframe, so 7m, 30m and 1h show the same
  lines (they were worked out from each chart's own candles).
- Older fixed FRVP drawings are removed once per symbol: only the live FRVP stays.
- Full-screen chart on a phone (upright too) starts with the controls hidden.

### Added / fixed (chart: auto trend lines; time axis always on screen)
- Probable trend lines from 30m swing points, live: a falling red dashed line through two lower
  swing highs and a rising green dashed line through two higher swing lows, each the newest
  one no 30m close has broken, extended 3 hours right. Indicators menu: "Trend lines (30m
  swings, auto)", on by default. Not saved or editable; nothing trades on them.
- The chart's height fits the window (Trade screen on a computer, Charts page, full screen
  with controls), so the time axis with dates and hours is no longer cut off below the screen.

### Changed (phone full-screen chart; chart switches on by default)
- Full-screen chart: ☰ / "▴ Hide" hides the controls so the chart fills the screen; on a short
  screen (a phone held sideways) it starts hidden. The indicator box shrinks to one line.
- "Fit" on the chart puts the price scale back on auto (after zooming or dragging it) and
  scrolls to the latest candle.
- Value area, OB ideas and the live FRVP are on by default on every device (they were
  saved per browser, so a phone never had them). Turning one off is remembered; deleting the
  live FRVP turns it off. Indicators menu: "FRVP live" switch.

### Changed (chart time axis)
- Chart x-axis in local time (IST) like Delta's: hours on intraday ticks, "15 Dec" where a
  day starts, month and year further out; the crosshair shows "Tue 15 Dec '26 14:35".
  It was UTC before.

### Changed (missed ideas: every zone rejection; one FRVP)
- Near misses are now every first rejection from a 30m order block, buy or sell, whatever the
  4h trend (a wick into the zone, at most 1 ATR past it, and a close back outside), not only
  setups the value-area filter removed. Each says why the strategy skipped it: against the
  4h trend, no clear trend, a weak candle, a wide stop, outside the value area. One per zone;
  a zone the strategy traded isn't repeated. Alerts go to the missed-ideas channel as before.
- Chart: the grey near-miss marker names the first reason ("BUY? 44,100 · against 4h trend").
- Adding the live FRVP replaces older FRVP drawings on that chart.

### Added (near-miss alerts; trade-ideas channel)
- Near misses (every OB rule but the value area) are posted too (`signal.near`, amber, info
  level, no phone push): the 30m order block price came back to (zone and when it formed),
  the price it was rejected at, why the strategy skipped it (with the value area then),
  entry / stop / 2R / 4R and "Enter at your own risk: not a strategy signal".
- OB idea cards also tell that story ("There was a 30m supply order block at … ; price came back
  into it and was rejected at …").
- `MATTERMOST_IDEAS_WEBHOOK_URL` and / or `MATTERMOST_IDEAS_CHANNEL` (e.g. btc-missed-ideas):
  near misses go to their own channel; full OB ideas go with the BTC alerts.

### Added (near-miss OB ideas)
- The 7m OB ideas on the chart also show **near misses**: setups that met every OB rule but the
  value-area filter, as a grey circle "SELL? 45,900 · outside value area", so a filtered setup
  is visible with its reason. Not traded, not alerted, no entry / stop lines (the backtested
  rules are unchanged).

### Added (FRVP drawing tool)
- Chart → Draw → **Volume profile (FRVP)**: click where a range starts and where it ends; it
  draws the volume traded at each price in that range (rising-candle volume teal, falling red,
  from the range's left edge), the POC (orange) and the value area (VAH / VAL, 70 %), and
  colours the major low-volume gaps yellow out to the right edge (zones price often comes back
  to fill). Saved per symbol with the other drawings; select and Delete as usual. Mark-price
  candles have no volume: then it is a time profile (said on the chart).
- Draw menu: **FRVP: yesterday's high → today's low (live, 30m)**: one click adds an FRVP from
  the candle with the previous UTC day's high to the candle with today's lowest low so far; it
  follows every new low and moves to the next day by itself; the chart switches to 30m.

### Added (pop-ups with sound and vibration for alerts)
- Settings → Alerts → **Pop-ups in the app for**: critical only / important and critical
  (default) / every alert. Each pop-up chimes and vibrates (louder for critical); order events
  keep their own sounds (no double chime). Non-critical pop-ups hide after 10 s; critical ones
  stay until dismissed. Calendar, BTC moves and OB ideas always pop up. Per device.

### Fixed (/deploy hid a GitHub problem)
- `/deploy` in Mattermost said "The server runs the latest commit" also when the deployer could
  not read GitHub (git fetch failing): it now shows the fetch error and when GitHub was last
  checked (the Deployments page already showed the error).

### Changed (calendar links)
- Each calendar entry: **News** (Google News for that release, last 2 days), **Calendar**
  (that day on ForexFactory) and **Our headlines** (the News page filtered for the event).
- News page: a search box (also `?q=`); when our feeds have nothing on it, a Google News link.

### Changed / Added (chart in a new tab; multi-chart)
- Chart **⤢ Full screen** opens the chart in its own browser tab (`/app/chart/<symbol>?res=`):
  the whole window, no app menu, its own symbol and timeframe pickers (kept in the address).
- New page **Multi-chart** (menu, and a **▦ Multi-chart** button on the chart): 1, 2 side by side or 2 × 2 charts, each with its own symbol
  and timeframe (default 7m, 30m, 4h, 3m: the strategies' timeframes), remembered on the
  device; one column on phones. **⤢ Full window** opens it in its own tab
  (`/app/multichart/full`), and the full-screen chart tab has a **▦ Multi-chart** button
  that switches that tab to it.

### Added (calendar links)
- Economic calendar entries have **Details** (that day on ForexFactory's calendar: release notes,
  the actual number once out) and **Headlines** (the app's News page); the Mattermost calendar
  alerts link to the same page. The free calendar feed itself has no per-event links.

### Added (value area and OB buy / sell ideas on the chart, with alerts)
- Chart → Indicators: **Value area (3 days)** draws VAH / POC / VAL, and **OB buy / sell ideas
  (7m)** puts BUY / SELL markers where the OB zones rules (4h trend, 30m zones, strong rejection
  close, value area) fire on 7m candles, plus the newest idea's entry, stop (1R) and 2R / 4R
  targets for 6 hours. `GET /market/ob-signals`.
- Each new idea is posted (once) to Mattermost and as an app pop-up with entry, stop and
  targets (`signal.ob`); a manual idea, never placed by the bot. `OB_SIGNAL_MINUTES` (7;
  0 = no alerts), for the trade symbols.

### Added (Commands page)
- New app page **Commands** (menu; phone: More): every Mattermost slash command with what it
  does, an example, and which ones touch real money (LIVE) or ask for the code (CODE);
  searchable; plus how they are set up in Mattermost. `/… help` in Mattermost points to it.
  No new slash commands need registering: new options are sub-commands (/bot report …).

### Added (OB zones fixed-target copy; paper trading on all)
- New strategy `ob_zones_tp`: OB zones' entries with a fixed 1:4 take-profit and no trailing
  stop, a comparison copy (backtest +0.60R per trade vs +2.14R for the trailing version).
- Migration 0031 puts all four strategies (OB zones, OB zones fixed target, mtf_trend,
  ob_bands) in Paper and unpaused, and the pullback bot in Paper if it was off; anything already
  live is left alone. On a live server Paper is simulated: no orders.
- Strategy runner guard: an order-sending strategy (live, or Paper on testnet) never enters
  while another one has an order or a position on the same symbol (Delta keeps one net
  position per symbol). Simulated paper strategies are not limited.

### Added (order-flow data and research)
- The market-data agent fetches Delta's funding rate and open interest as 5m candles
  (`FUNDING:<sym>`, `OI:<sym>`, every 5 minutes); `scripts/server.sh backfill-flow` loads 180
  days of them plus real 1m BTC candles (with volume). Trades with the aggressor side were
  already recorded (`ticks`, kept 365 days), which is the footprint data.
- `scripts/server.sh research`: read-only backtest of the three strategies on the server's real
  data with each order-flow filter (volume value area, funding not crowded, open interest
  rising, footprint) and, for each, a random cut of the same size: a filter counts only if
  it beats random on all three strategies in both halves (engine/scripts/flow_research.py).
- Value-area filter checked against random cuts (180 days): real for OB zones (random beats it
  in 4 % of draws), likely for ob_bands (8 %), noise-level for mtf_trend (20 %).

### Added (value-area filter)
- Strategy setting **Value area filter (days, 0 = off)**: trade only when the entry price is
  inside the range where BTC spent 70 % of its time over the last N days (30m market profile).
  On (3 days) for OB zones, mtf_trend and ob_bands (default and saved setting, migration 0030).
  Part of the strategy logic, so backtest, paper and live apply it the same way. Backtest:
  OB zones +2.14R vs +1.27R per trade, mtf_trend +1.30R vs +1.08R, ob_bands +1.62R vs +1.14R,
  smaller drawdowns.

### Changed (break-even at +2R)
- OB zones, mtf_trend and ob_bands move the stop to the entry once a trade is +2R (default and
  saved setting, migration 0029): trades that were +2R no longer come back to a full -1R loss.
  Backtest: same or better R per trade, about twice the wins, smaller drawdowns.

### Changed (mtf_trend and ob_bands tuned; scalping rejected)
- mtf_trend: 30m entries and a 10-ATR trailing stop (backtest +1.11R per trade vs +0.23R).
- ob_bands: trend from the 4h EMA instead of the Bayesian indicator, strong rejection close,
  10-ATR trailing stop (+1.12R vs +0.37R). New defaults and saved settings (migration 0028).
- Scalping on 1m / 3m tested and rejected (every variant lost, even before fees).
  Results: `docs/strategies/tuning_2026-12.md`.

### Changed (Default order size explained)
- Risk page, setup card and the Mattermost refusal now say plainly that Default order size is
  for LIVE (real money) orders from Mattermost and the order ticket, that 0 keeps Mattermost
  orders off on purpose, and how to switch them on; paper trading and the bot never use it.

### Changed (setup card as tables)
- The Mattermost setup card shows ruled tables: Entry / Now / Stop-loss / Take-profit with
  icons and each level's distance from the entry (points and R); Risk : Reward, after fees
  and size; then Place order and the auto-trading bot's note. Same information as before.

### Changed (clearer Risk and strategy settings)
- Risk page: a "What the words mean" box (R, contracts, notional, equity, M, leverage, ATR,
  mark price, paper / live); the limits grouped into Order size, Daily loss limit, Protection,
  Trailing stop, Bot and strategies, How big positions may get, each with a one-line
  explanation; rarely changed limits under "Advanced". The fixed dollar limits (order /
  position / total) are hidden while equity-based limits (M) are on, since they are not
  used then (still enforced if M is set back to 0).
- Strategy settings: every setting explains itself in plain words (shown, not on hover, so
  it works on the phone); the backtest-tuned ones are under "Advanced settings".
- `/bot` hints say what the numbers are (risk 5 = $5 a trade, trades 3 = 3 live trades a day).

### Added (live bot leaderboard; paper takes every trade)
- **Leaderboard (live)** on the Dashboard and Bot -> Overview (phone: cards): every strategy and
  the pullback bot ranked by R so far (closed trades plus open ones at the current mark),
  P&L, closed trades, win rate, R per trade, the open trade now; Paper / Live, Today (from
  00:00 IST) / 7 / 30 days / All; refreshed every 10 s (`GET /bot/leaderboard`).
- Paper takes every trade it can: no trades-per-day cap, no daily loss limit, no circuit
  breaker, and strategy paper trades no longer skip while a real position is open. Only the
  news blackout still applies (paper fills around releases would be unreal). Live keeps all
  its limits (trades per day on the Bot page, Risk page limits, circuit breaker).

### Added (news blackout, circuit breaker; live strategy trades in the ledger)
- Risk page: **News blackout** (30 min): no new bot / strategy entries from 30 minutes before
  to 30 minutes after a high-impact release (CPI, FOMC, NFP ... from the calendar).
  **Circuit breaker**: a strategy (or the pullback bot) that lost 4 trades in a row, or 3R in
  total today (UTC), opens nothing more until tomorrow, with one Mattermost alert
  (`strategy.paused`). Paper and live alike; open trades keep their stops; manual orders are
  not blocked. Switching off or loosening needs step-up (engine/common/trading/entryguard.py).
- Fixed: live strategy trades were not in the bot ledger, so Bot -> Analysis, the auto-trading
  report and the circuit breaker missed them. They are now recorded on the fill (real average
  fill price) and closed with the real exit fill (stop, trailing stop, target, trend turn).

### Added (auto-trading results report: daily, weekly, monthly)
- Mattermost table of every strategy that traded (pullback bot and strategies, paper and
  live): trades, win rate, R per trade, total R, P&L (and rupees), with the winner (most
  total R). Sent at the daily summary time: the last 24 h every day, the last 7 days on the
  weekly report day, the month before on the 1st; only when there were closed bot trades,
  each once (alert log). `/bot report`, `/bot report week`, `/bot report month` (month so
  far) send it now. Same numbers as Bot -> Analysis (engine/agents/alerts/botreport.py).

### Added (global trailing stop switch; OB zones on 3m)
- Risk page -> **Trailing stop (global)**, on by default: manual positions (app, setup cards,
  TradingView, Delta itself) and the bot's trades, live and paper, trail their stop
  `trail_atr` (10) x the ATR(14) of `trail_minutes` (30) candles behind the best price once
  `trail_after_r` (1) R in profit; the stop only moves in the position's favour. Live: the
  new trail manager (reconciliation agent) moves the position's stop-loss order on Delta
  through Risk -> Execution (origin `trail`, alert `trail.move`); paper bot trades use the same
  rule on the same candles. Strategies keep their own trailing settings but trail only while
  the switch is on. Switching it off needs step-up. Migration 0027 (`trail_state`).
- OB zones (`ob_zones_7m`) now enters on 3m candles (backtest, 180 days of BTC: +1.19R per
  trade with the trailing stop; a fixed 1:2 target made +0.19R, and lost on mtf_trend and
  ob_bands). Its saved setting moves from 7 to 3 if unchanged.

### Changed (paper = live: strategy paper trades run the live steps on a simulated exchange)
- On a live server a strategy in Paper now goes through exactly the steps of a live trade:
  limit or market entry, limit expiry after `limit_bars`, fill, protective stop, break-even
  and trailing stop recomputed on each closed bar with the current ATR, exits on the 4h trend
  turning, the fixed target and the time limit. Only the exchange is simulated on 1m candles
  (mark price when recorded, like the live stop trigger): a limit fills when a candle reaches
  it, the stop triggers when a candle crosses it, bar-close exits fill at the close like the
  live market order (taker fee). Trades stay in the bot ledger (`runner_managed`, migration
  0026), so Bot -> Analysis shows what live would have done. Replaces the earlier replay.

### Changed (paper testing: 1000 contracts; strategies' paper trades now trail)
- `PAPER_CONTRACTS` (default 1000): paper trades (bot paper mode and simulated strategy paper
  trades) use this size instead of sizing by risk; 0 = by risk. Live is never affected. R
  stays honest: risk_usd is worked out from the real size and stop.
- Fixed: on a live server a strategy's paper trade was closed at a fixed stop and a 2R target,
  not with the strategy's own exits. It now replays them on 1m candles: break-even, the
  trailing stop (ATR fixed at entry) and the strategy's target, or no target when it trails
  (migration 0025: `bot_trades.trail`, result `trail`). The trailed stop shows as the trade's
  stop-loss. Not simulated: the exit on a 4h trend flip.

### Changed (BTC only for the bot and strategies; trail 10 for OB zones 7m)
- New `TRADE_SYMBOLS` (default `BTCUSD`): the auto-trading bot and the strategies (paper or
  live) trade only these. ETH setups still show on cards and charts; the card says the bot
  skipped them. A strategy's Symbol list offers only these; migration 0024 moves strategies
  set to ETHUSD to BTCUSD (an open ETH strategy trade is still managed until it closes).
  `mtf_trend` now defaults to BTCUSD.
- OB zones 7m: trailing stop 10 x the 30m ATR (was 8) after a trail sweep on 180 days of BTC
  (+1.13R vs +0.82R per trade; last 60 days +0.95R vs +0.06R). Fixed targets lost money.
  Results in `docs/strategies/ob_zones_7m.md`.

### Added
- `docs/ai/kaggle-qwen.ipynb`: run a local Qwen model with Ollama on Kaggle and reach it
  through a Cloudflare quick tunnel (outputs cleared).

### Added (Bot -> Analysis: paper / live results per strategy; /ask paper)
- New **Analysis** tab on the Bot page (`GET /bot/analysis?mode=paper|live&days=7|30|90|0`):
  per strategy trades, win rate, R per trade (P&L / planned risk, fees in), total R and USD,
  profit factor, max drawdown in R, worst losing run, last 10 trades, refused / unfilled
  counts, a cumulative-R curve, the latest finished backtest of that strategy and a verdict
  (too early under 20 trades / losing / watch / on track for live_small).
- "Where it wins and loses": long vs short, IST time of day, symbol, entry kind, exit, for all
  strategies or the one you click.
- The AI analyst's snapshot now includes these results (paper and live, 30 days and all time),
  and `/ask paper` asks for a review: what works, what doesn't and why, against the backtest,
  and what is ready for live_small. Still read-only.

### Fixed
- BTC fast-move alerts were held back for the first 30 minutes after a server restart.

### Added (economic calendar alerts and BTC fast-move alerts)
- The news agent reads the public economic calendar (ForexFactory weekly JSON, hourly) and keeps
  high-impact and key US releases (CPI, PPI, PCE, FOMC / Fed rate, NFP, unemployment, claims,
  GDP, retail sales, ISM, JOLTS) in `econ_events` (migration 0023).
- Alerts **30 min before, 5 min before and at release** (events at the same minute are grouped),
  each sent once and only while fresh: a Mattermost card with forecast / previous plus a
  pop-up in the app. The feed has no "actual" value; the figures follow in the news headlines.
- **BTC fast-move alert**: BTC moves at least `BTC_MOVE_PCT` (1%) within `BTC_MOVE_MINUTES`
  (15), with a 30-minute cooldown. Pop-up plus Mattermost.
- Optional own channel for calendar and BTC alerts: `MATTERMOST_BTC_CHANNEL` (a channel name,
  through the main webhook) or `MATTERMOST_BTC_WEBHOOK_URL` (a second webhook).
- News page and Dashboard: "Economic calendar (US)" with IST times and countdowns.
  `GET /news/calendar`.

### Fixed (Mattermost setup card: what Place order does, what the bot did)
- The setup card now says where **Place order** goes: "LIVE · real money on Delta · N
  contracts (Risk page default) · asks for your code" (testnet: demo money), or that it is
  **off** when the Risk page's Default order size is 0 (it used to say "Risk page default").
- New "Auto-trading bot" line: what the bot did with this setup and why it skipped, e.g.
  "PAPER: skipped: WAIT setup and limit entries are off (Bot page -> Overview)", "OFF",
  "today's 3 trades are used", "a BTCUSD position is open".
- "Valid until" shows a real time (UTC and IST) instead of `<t:...:t>`; the green circle emoji
  uses Mattermost's name (it showed as `:green_circle:`).

### Added (AI analyst in Mattermost: /ask, read-only)
- `/ask <question>` in Mattermost: Claude (Opus 5.5, medium effort) answers with a snapshot
  of the market (trend report 15m-1d, 4h EMA 50/200 trend, newest 30m order-block zones,
  headlines) and the account (equity, positions, open orders, risk limits, running strategies,
  open bot trades). One API call per question, **no tools**: it cannot place, change or cancel
  anything; data is wrapped as data and headlines can't instruct it. Replies in the channel
  after a "Thinking" note (Mattermost's delayed reply, posted only to the internal
  Mattermost). Audited; `AI_DAILY_LIMIT` per day (default 40); refusals and API errors come
  back as plain messages. Needs `ANTHROPIC_API_KEY` in the server's `.env`, passed to the API
  container only (blanked for every trading agent). Runbook §9 step 11.

### Added (chart: SL / TP lines you can drag to modify the order)
- The chart labels protective orders: red **SL** and green **TP** lines (stop-loss / take-profit
  orders), limit orders by side, and the SL / TP a pending entry gets when it fills ("on fill").
- **Drag a limit, SL or TP line to move it**: on release the order is modified (Modify ->
  Risk -> Execution, as from the Orders page); refused or failed, the line goes back and the
  reason is shown. With a finger (phone) a Move / Cancel bar asks first, so scrolling cannot
  move a stop by accident. Lines that can be dragged show ⇅ and an up-down cursor. The "on
  fill" SL / TP of a pending entry are not draggable yet (Delta's edit-bracket call).
- The chart's open orders also refresh every 15 s (as the Orders page), not only on live events.
- Phone tables: also re-checked when a table grows without a DOM change (fonts, late layout).

### Added (Risk: limits from the account equity)
- Two Risk settings: **Dollar limits as x equity** (M) and **Max daily loss as % of equity**
  (D). When set they replace the fixed dollar limits, from the live equity: order notional
  M x equity, position 1.2 M, total exposure and every correlated group 1.5 M; daily loss D %
  of the equity at the UTC day start. Limits grow and shrink with the account; unknown equity
  refuses the order (fail closed). Off (0) by default; switching on, raising, or switching off
  (back to the fixed amounts) asks for the code; lowering does not. The order size tiers'
  contract cap still applies on top.

### Added / Fixed (phone chart, price strip)
- Chart: **⤢ Full screen** button (Trade and Charts): the chart fills the screen; ✕ Close or
  Escape returns. On phones the Trade screen's Chart tab is taller (64 % of the screen, was 58 %).
- Price strip: Bid / Ask showed an impossible bid (49,960 above an ask of 47,956): the best bid
  was the first stored level, whatever its order. Now the highest bid and lowest ask; a crossed
  book shows "—" instead.

### Added (strategy "OB zones, 7m entries" for the auto-trading bot)
- New library strategy `ob_zones_7m`: 30m order-block zones, entries on 7m candles in the 4h
  EMA trend, a strong rejection close, stops and an 8 x ATR trail sized by the 30m ATR. Starts
  paused; Paper / Live like the other strategies (every order Risk -> Execution, live needs
  the code). Backtest (180 days, fees in): BTC +0.82R over 45 trades, ETH +0.35R over 42; most
  profit in one trending month. `docs/strategies/ob_zones_7m.md`. Migration 0022.
- OB settings for any strategy: **Zones from timeframe** (zones from 15m / 30m / 1h, entries
  on the entry timeframe; each entry bar sees only zone bars closed by then), **Stops and trail
  sized by the zone timeframe's ATR**, **Strong rejection close**. Backtester and live runner
  pass the same zone candles; warm-up covers the zone timeframe.
- One strategy per symbol now applies to strategies that send real orders: on a live server
  Paper is simulated, so two strategies can paper-trade BTCUSD side by side.

### Added (Risk page: order size tiers)
- **Order size tiers** at the top of the Risk page: 500, 1,000 ... 5,000 contracts. Pick one
  and press Apply: its limits become the risk limits for every future order (open orders are
  not changed). Each tier has its own values for max order size and notional, position
  notional, total exposure, leverage, daily loss, PnL asset, open orders, liquidation
  distance, price band, mark age and orders per minute; editable and saved per tier (editing
  the applied tier applies at once). Unedited tiers come from the size at today's BTC price
  (order notional 1.05x, position 1.25x, exposure and the BTC+ETH group cap 1.5x, daily loss
  1 % of one order, 100x with a 0.25 % liquidation-distance minimum). Moving to a bigger tier
  asks for your code; a smaller one applies at once. The page warns when a limit was changed
  by hand after applying. Audited, Mattermost alert. Migration 0021.

### Fixed
- Lowering a correlated group's cap (e.g. BTC+ETH) on the Risk page asked for step-up as if
  it raised risk; only raising a cap, removing a group or changing its symbols does now.

### Fixed (VJ_Bayesian + OB indicator: filtered entries and their alerts never fired)
- With "hysteresis + debounce" on and "bars to confirm hold" >= 2 (the defaults) a ▲ / ▼ (and
  its TradingView alert) could never fire: the hold was required on the raw-cross bar itself,
  where it cannot pass. Now, with hysteresis, the entry fires on the bar the hold is confirmed
  (the posterior has stayed beyond the band for "bars to confirm hold" bars), if the other
  filters pass there; without hysteresis, on the raw cross as before. Same change in the Pine
  script (`docs/tradingview/delta-btc.pine`; paste it again and re-create the alerts), the app's
  chart (`web/src/indicator/bayes.ts`) and the server copy (`engine/strategies/bayes.py`). BTC 7m,
  180 days, default settings: 207 raw crosses, 46 entries (0 before). The Pine log now explains
  confirmed signals that a filter blocked.
- The parity fixture had no hysteresis entries to compare (because of the bug); it now has a
  case with them, and its generator is in the repo (`web/src/indicator/parity.gen.test.ts`).
- Phone e2e: the Quick Trade test clears an urgent pop-up from other tests before tapping.

### Added (strategy research: "Trend zones")
- `docs/strategies/trend_zones.md`: OB bands with 30m order-block zones and the 4h EMA 50/200
  trend (instead of the Bayesian indicator on 7m). BTC, 180 days of testnet mark price, fees
  in: +1.51R per trade over 38 trades, PF 4.2, max drawdown 3.1 %, all four quarters positive
  (as shipped on 7m: -0.14R, drawdown 44.5 %); robust to neighbouring settings; on ETH (not
  tuned on) small and patchy. Paper first.
- OB bands / MTF trend settings: Entry timeframe now also **20m, 30m and 1h**.
- `docs/tradingview/trend-zones.pine`: the same rules as a TradingView strategy (Pine v6, 30m
  chart) with webhook alert messages for the platform (`long` / `short` with the stop-loss and a
  far take-profit; `exit_long` / `exit_short` from the trailing stop and the trend flip).

### Added (amounts in rupees)
- Settings -> Account -> **Amounts in rupees**: a USD -> INR rate (the one Delta shows on its
  deposit / withdraw screen; Delta's API has no conversion rate, so none is guessed). With it,
  "≈ ₹" (Indian grouping, ₹8,55,950) appears next to dollar amounts: Dashboard equity,
  change, realized and unrealized P&L; the bot card and Bot page results; Positions uPnL;
  Mattermost daily summary, weekly report and the bot's trade-closed messages. Display only:
  every amount stays in USD. Empty = no rupees. Stored on the server (migration 0020,
  `display_settings`), audited, sent with `/app-config`.

### Added (weekly performance report in Mattermost)
- Every Sunday at the daily summary's time (21:00 IST by default; `ALERT_WEEKLY_REPORT_DAY`,
  empty = off) a weekly report card: equity change; your closed trades (round trips from
  fills: manual, Delta app, TradingView and strategies alike) with win rate, net against the
  previous week, average win / loss, profit factor, best / worst, per symbol and long vs
  short; the bot, paper and live apart, with win rate, average R, per strategy and market vs
  limit entries (and limits not filled); orders refused by Risk and kill switch uses. Green
  or red by the week's net. Sent once (a restart does not repeat it).
- `/bot week` in Mattermost shows it now, for the last 7 days (only to you).

### Added (smarter bot entries: limit orders for WAIT setups)
- Bot page -> Overview: **Also take WAIT setups with a limit order at the entry** (off by
  default) and **Cancel if not filled after (min)** (default 15). A WAIT setup whose price is
  still away from the entry gets a limit order there with its stop-loss and take-profit, so
  the pullback fills it at a better price. Paper: filled when a 1m candle reaches the entry
  (stopped out at once if that candle also reaches the stop). Live: a limit intent through
  Risk -> Execution; the bot cancels it at expiry, or when another position on the symbol
  appears while it waits; a partial fill keeps the filled part. Unfilled limits show as
  "limit not filled" and do not count as trades. Turning it on for a live bot needs the code.
- Dashboard bot card: a waiting limit shows LIMIT, the price it waits for and the minutes
  until it is cancelled. Mattermost `/bot` shows the entry mode and waiting limits; alerts
  for the limit placed, filled and cancelled.

### Fixed
- The bot could take the same setup twice (same entry within 5 minutes); it now takes each
  setup at most once (also so an expired limit is not placed again with a stale order key).

### Added (bot at a glance; live trades in R)
- Dashboard bot card redesigned: tiles for today's P&L with dots for trades used (e.g. 2/3),
  all-time P&L and win rate; each open bot trade (PAPER or LIVE) with its live P&L in $ and
  in R (multiples of the trade's risk) and a bar showing where the price is between the
  stop-loss and the take-profit (entry marked); the last three closed trades (target / stop).
- Positions page: the same SL -> TP bar for every position protected by both (manual trades
  too, including ones placed on Delta), and the profit in R next to uPnL when it has a stop.
  Shared `web/src/components/RangeBar.tsx`.

### Added (sounds and vibration for orders)
- The app plays a short sound and vibrates (Android) when an order is placed, changed,
  cancelled or filled, a position closes (different sounds for profit and loss), an order is
  rejected, and on the kill switch. It follows the live stream, so orders from the bot,
  Mattermost, TradingView and Delta's own app sound too while TradeArena is open. A burst of
  events (a bracket order) makes one sound. Tones are generated (no audio files).
- Settings -> Alerts -> **Sounds & vibration (this device)**: Sounds / Vibration switches and a
  button to try each sound. iPhones play the sounds but cannot vibrate (no browser support).

### Fixed (phone layout: nothing runs off the screen)
- On phones, a table wider than the screen now turns into a list of cards (one per row,
  "label  value" lines; the label comes from the column header). Tables that fit stay
  tables; desktop is unchanged. Fixes the Risk page's stop-loss / take-profit table and the
  Deployments history pushing the page sideways, and the Devices / Sessions tables.
  `web/src/stackTables.ts`; opt out with class `no-stack`.
- Strategies board: columns stack on phones instead of running off the right edge.
- Deployments: "By" shows "Mattermost" instead of the Mattermost user id.
- Risk page: "1 lot" showed 0.00 for BTC (0.001 BTC); it now shows the full value.
- New phone e2e test opens every page and tab and fails if anything is wider than the screen.

### Added (weekly backup check in Mattermost)
- Every Sunday 09:30 IST the server downloads the latest backup, checks that both databases
  and `.env` can be restored (`recover.sh --check --notify`) and posts the result to
  Mattermost: green OK with the backup's time, size and tables; orange when the latest backup
  is over 2 days old; red FAILED with the step that failed. Timer
  `tradearena-backup-check.timer` (installed by `provision.sh` and by `recover.sh --check`);
  root runs an installed copy of the script, never the checkout.

### Added (new server after a loss: one script)
- `infra/vps/recover.sh`: on a fresh VPS, as root, sets the server up, asks for the backup
  password and storage key (hidden typing), restores `.env`, the database (TimescaleDB
  pre/post restore; tested against the server's image) and Mattermost from the latest
  backup, starts everything and lists what is left by hand (Delta key IP whitelist, tunnel
  connector). `recover.sh --check` on the current server proves the latest backup restores
  and changes nothing. Runbook §11.
- The nightly backup now also keeps Mattermost's System Console settings file.
- `server.sh prepare-db` (used by the recovery: data services + Mattermost's database only).

### Added (Server page: how the server is doing, renewal reminders, Grafana)
- New **Server** tab (More menu on phones): disk used / free, memory, CPU load and uptime as
  bars; the running version; Postgres database size with its largest tables; Redis memory;
  which agents are reporting; and an **Alarms** box at the top (disk at 80% / 85%, memory
  under 10% free, CPU overloaded, an agent not reporting, renewal close or overdue).
- **Server renewal**: set the renewal date, provider and notes on the Server page (audited).
  Reminders go to Mattermost and the phone 30, 14, 7, 3 and 1 days before and on the day,
  each once. A disk-almost-full alert (85%) is sent too, at most every 6 hours.
- **Grafana card**: an "Open Grafana" button when Grafana is running, otherwise the exact
  steps to turn it on (`GRAFANA_ROOT_URL` is shown there; set `GRAFANA_ROOT_URL` in `.env`
  so the button points at it).
- Migration 0018 (`server_info`).

### Added (is the bot running, and on which strategy?)
- Bot page **Running now**: every active strategy with its PAPER / LIVE badge and whether its
  engine reports (setups agent for Pullback, strategy runner for MTF trend / OB bands):
  "running, checked Ns ago" or "not running" with what to do. Dashboard bot card: one line
  "Running: ...". The live stream now carries the setups and news agents' health.
- Mattermost `/bot` also lists the other strategies that are on and the bot engine's state.

### Fixed (strategy settings from the Bot page)
- "Settings & backtest ->" on the Bot page opened the Strategies page without selecting the
  strategy, so its settings (and their Save button) were not shown; it now opens
  `/strategies/<name>` with that strategy's settings scrolled into view.
- The OB bands strategy was labelled "vj_bayes_ob" on the Bot page, the name of the chart
  indicator (chart only, no Symbol setting); it is now "OB bands (uses vj_bayes_ob)".

### Added (strategy library on the Bot page)
- Bot page **Strategies** tab: every strategy in one list with its own **OFF / PAPER / LIVE**
  buttons and paper results: Pullback (bot; settings inline), MTF trend and **vj_bayes_ob**
  (the OB bands strategy, Bayes + order blocks), with "Settings & backtest ->" to the
  existing editor. Runner strategies use the existing state rules (code for Paper / Live,
  none to switch off; one strategy per symbol). Bot trades show their strategy.
- New strategies plug in as code: a strategy module + its settings schema in
  `engine/strategies/registry.py` (the settings form is generated), then it appears here.

### Fixed (safety)
- On a live server the strategy runner's **Paper** state sent real orders (it was built when
  paper meant testnet). Now, with `DELTA_ENV=production`, Paper never sends an order: each
  signal becomes a simulated trade in the bot ledger (closed at SL / TP, with fees; the
  runner's trailing stop is not simulated). On testnet, Paper still trades testnet.
- Strategy descriptions no longer say "Live runner not built yet" (migration 0017).

### Added (bot controls and strategy settings in the app)
- Bot page tabs Overview / Strategy / Trades. Overview: **OFF / PAPER / LIVE** buttons
  (LIVE: a "real money" confirmation, then passkey / code) and the caps (risk per trade,
  trades per day). Strategy: the pullback strategy's settings - trend timeframes (15m / 1h /
  4h / 1d), direction (both / long / short), symbols, 5m filter EMA, 3m entry EMA, pullback
  zone depth, touch window, minimum R:R after fees, setup validity - with ranges, Undo and
  Defaults. They drive the bot and the setups (`/entry`, posted setups) alike.
- `PUT /bot/config` (migration 0015 `bot_config.params`): Off / Paper and lowering caps at
  once; going live, raising a cap, or changing a live bot's strategy needs step-up; audited
  and alerted. `StrategyParams` in `engine/analysis/entry.py` validates the settings.

### Added (trade monitor)
- Rule-based monitor (`engine/agents/setups/monitor.py`, in the setups agent, every minute;
  no AI) for every open position (any origin) and resting order, posting to Mattermost only
  on a change: +1R (consider stop to breakeven, with a **SL -> breakeven** button), +1.5R
  (consider taking half, **Close 50%**), take-profit close, price near the stop (**Close**),
  the 1h trend turning against the position (at most hourly), a status note every
  `WATCH_STATUS_MIN` minutes (default 30: PnL, R, distance to stop / target), and limit
  orders resting 20+ min with price 0.5 %+ away (**Cancel order**). Each event once per
  position. Buttons are signed and go through Risk (no code: they only reduce risk).

### Added (bot in the app: PAPER vs LIVE at a glance)
- **Bot** page in the menu: a big PAPER (blue) / OFF / LIVE (red) banner with what it means,
  the caps and strategy, paper and live results (today, all time, win rate, PnL), and every
  bot trade with its PAPER / LIVE badge, SL / TP, result and PnL (`GET /bot`).
- Dashboard **Auto-trading bot** card: mode, today's trades and PnL, open bot trades.
- **🤖 BOT** badge on orders and positions the bot placed (Orders, History, Positions, the
  Quick Trade position card) and **🛡 GUARD** on the guard's protective orders.

### Fixed
- Urgent pop-ups sat over the top-right of the page (e.g. History's "Export fills CSV");
  on wider screens they now appear bottom-right.

### Added (auto-trading bot)
- The setups agent can trade by itself (`engine/agents/setups/bot.py`, migration 0014
  `bot_config`, `bot_trades`). **Paper** by default: READY setups become virtual market
  fills on live prices, closed at SL / TP from 1m candles (stop first if a candle hits both),
  with fees; no orders. **Live** after `/bot live` + authenticator code: market order with the
  setup's bracket as an intent (origin `bot`) through Risk -> Execution.
- Caps: $5 risk per trade (size from the stop and the symbol's $ per point, never above the
  max order size), 3 trades per UTC day, one open bot trade per symbol, never on top of an
  open position (live), the Risk page's daily loss also for paper, nothing under the kill
  switch. Opens and closes are posted to Mattermost (robot cards, PnL coloured).
- `/bot` in Mattermost: mode, caps, today's and all-time results (trades, win rate, PnL),
  open trades; `/bot off`, `/bot paper` at once; `/bot live`, `/bot risk N`, `/bot trades N`
  (raising) with the authenticator code (dialog or `/bot confirm <code>`); audited.

### Added (deploy from Mattermost)
- `/deploy` in Mattermost: running commit, deployer state, last deploy, new commits (with
  CI), **Deploy latest** / **Deploy when flat** buttons; the button asks for the
  authenticator code (dialog, or `/deploy confirm <code>`), then queues the same deploy
  request as the app's Deploy button (same rules: deployer online, commit on main, CI green
  when required, one at a time). The result is posted back as before.

### Fixed (order refused by Risk: say why, offer the fix)
- Quick sheet and Advanced ticket (and its review) show each failed Risk check in plain
  words with the fix: Set leverage, "Risk limits →", smaller size, closer price, and so
  on, and re-check after a fix. Quick sheet: leverage chips within Delta's maximum and
  your Risk limit; the Hold button is pinned at the bottom of the sheet (it could scroll
  out of view on smaller phones). The refusal shows above the Hold button, with one
  "Risk limits →" and "Use N lots (largest allowed)" from the failed size / value limits.

### Added (Quick Trade on phones)
- Phones open **Quick Trade** on the Trade tab: symbol pills, big live price with a 3 h mini
  chart (tap for the full chart), your **position** card (side, lots, entry, live PnL $ and
  % of margin, SL / TP with points and $, liquidation; Close 50 %, Close, SL to breakeven),
  open orders with Cancel, and big **LONG / SHORT** buttons.
- Order sheet: Long / Short, Market / Limit (limit pre-filled at the best bid / ask, tick
  steppers), size starting at the Risk page's default ("= $x per point"), SL / TP in points
  from the points table (or stop % / R:R) with prices and $, a summary (risk $ / reward $,
  R:R after fees, margin, leverage, liquidation, Risk's verdict from the preview) and
  **hold to confirm** (~0.9 s; Enter for keyboards). Step-up and Risk apply as always.
- "Advanced" switches to the full Chart / Trade / Book / Positions screen ("Quick trade"
  back); the choice is remembered. Desktop unchanged.

### Changed (phone layout)
- Phones (< 800 px): a bottom tab bar (Dashboard, Trade, Positions, News, More; More opens
  the other pages and the theme picker) instead of the sideways-scrolling top menu.
- Trade on phones: compact price strip, section tabs Chart / Trade / Book / Positions (one
  at a time; the page went from ~3,600 px to one screen), a taller chart with its help text
  folded into "About this chart", a sticky Buy / Sell bar that opens the ticket on that
  side, and the ticket's Review button kept in reach. Desktop unchanged.

### Added (position guard: every position gets SL / TP)
- Every reconciliation cycle, any open position without a stop-loss and / or take-profit
  order, including positions opened by hand on Delta's website / app, gets them after a
  30 s grace period: a Delta **position bracket** (`POST /v2/orders/bracket`, verified in
  docs.delta.exchange; closes the whole position; stop triggered on the mark price) through
  Risk -> Execution (new action `set_position_bracket`, origin `guard`). Distances from the
  Risk page (points table, else stop % and R:R) measured from the entry, or from the mark
  if the price is already past that level; never beyond liquidation. Critical alert (pop-up,
  Mattermost) when a stop-loss was missing. Retried every 5 min while still unprotected.
- Risk checks for it: open position, stop on the loss side of the mark and before
  liquidation, target on the profit side. Allowed with the kill switch on (protective).
- Risk page toggle `auto_protect_positions` (on by default; switching it off needs step-up).

### Changed (less noise: critical only)
- News has its own **News** page in the left menu (all headlines, filters). The Dashboard
  box shows only **critical** headlines (score >= `NEWS_CRITICAL_SCORE`, default 8), and only
  critical headlines go to Mattermost / the phone (before: every MAJOR one).
- **Urgent pop-ups** in the app: every critical alert (kill switch, liquidation risk, agent
  down, deploy failed, ...) and every critical headline pops up top-right and stays until
  dismissed (up to 4; Dismiss all).

### Added (SL / TP in points per symbol)
- Risk page table **Stop-loss / take-profit in points, per symbol** (add, edit, delete; R:R
  shown): a row replaces the stop % and R:R for that symbol in the order ticket, Mattermost
  setups and TradingView auto-brackets. **Auto-fill from the data**: SL = 1.5 x ATR(14) of
  15m candles, TP = SL x R:R, with the price and stop %. Changes need step-up and are
  audited (migration 0013 `bracket_presets`; `GET/PUT/DELETE /bracket-presets`).
- **What a point is worth**, per instrument from Delta's product data: 1 lot, $ per point
  per lot (BTCUSD 0.001, ETHUSD 0.01), lots for $1 per point (1000 / 100), the value at
  your default order size, maker / taker fees; the points table shows $ at SL / TP at that
  size. $ = lots x $ per point per lot x points.

### Added (entry setups and orders from Mattermost)
- `/entry [btc|eth]` and an auto-posting `setups` agent (max 4 / hour): short-term long or
  short setups only with the 1h + 4h trend; pullback entry at the 3m EMA 20 (zone half a 5m
  ATR), ready / wait trigger, SL / TP from the Risk page (stop %, R:R), R:R after fees,
  noise warnings; setups that fees make worse than 1:1 are skipped
  (`engine/analysis/entry.py`).
- **Place order** button -> authenticator-code dialog -> limit order with bracket SL / TP,
  as a `mattermost` intent through Risk -> Execution (one per setup); fallback
  `/entry confirm <id> <code>`; **Close** button and `/close [btc|eth]` (reduce-only, no
  code). Buttons are HMAC-signed and expire; wrong codes lock after 5.
- Risk page: **Default order size (contracts)** per symbol. The app's order ticket starts at
  it (change per order); Mattermost orders always use it (0 = off).

### Added (Mattermost: clearer alerts and a /trend bot)
- Alerts in Mattermost are cards with a coloured bar by type: profit green / loss red (daily
  summary, closed positions), buy green / sell red, critical red, important orange, info
  blue, news by topic (crypto orange, forex purple, world grey), deploys and recoveries
  green; an icon per kind; "key: value" lines become tidy fields; the daily summary shows
  equity, 24 h change, fills and positions with green / red dots; news cards link the
  article and say why it matters for BTC / ETH (`engine/common/mmformat.py`).
- `/trend [btc|eth]` slash command: a rule-based multi-timeframe read of the stored candles
  (15m / 1h / 4h / 1d trend vs EMA 20/50, RSI, ATR, 20-bar change), weighted bias, 24 h
  support / resistance, 1.5x ATR stop distance, funding and major crypto news, with a
  "what to do" line (long / short bias, wait if stretched, range when mixed). Read-only;
  token-checked; 20 per minute (`engine/analysis/trend.py`, `api/routes/mattermost.py`).

### Added (market news + self-hosted Mattermost)
- **Market news** box on the Dashboard: headlines that may move BTC / ETH from public RSS /
  Atom feeds (CoinDesk, Cointelegraph, Decrypt, FXStreet, ForexLive, BBC World by default;
  `NEWS_FEEDS`), scored by an explainable keyword list into crypto / forex / world topics,
  notable vs MAJOR; filter by topic or major only; matched terms shown. `GET /news`.
- `engine/agents/news` (no keys; XML parsed with defusedxml; 30-day retention; migration
  0012 `news_items`); new major headlines go to the ALERTS stream (max
  `NEWS_ALERTS_PER_HOUR`, default 6). Exported in Prometheus and checked by the deployer.
- Mattermost Team Edition on the server (compose profile `chat`, started when `.env` sets
  `MATTERMOST_DB_PASSWORD`): own database in the shared Postgres (`server.sh up` creates it),
  reached as `chat.<domain>` through the tunnel, phone push via Mattermost's test push
  service; the Alert agent posts to it over the internal network. Backups include it.

### Added (Deploy button)
- **Settings → Deployments**: the commits waiting on `origin/main` (with CI state when a
  read-only GitHub token is configured), Deploy latest / up to a commit, "deploy only when
  flat", roll back to an earlier commit, cancel a waiting deploy, history with each deploy's
  log. Deploy needs step-up and typing DEPLOY.
- `POST /deploy`, `GET /deploy`, `POST /deploy/{id}/cancel`; migration 0011
  (`deploy_state`, `deploy_requests`, at most one open request). The API never runs git or
  Docker.
- `engine/scripts/deployer.py` (standard library only) + `tradearena-deployer.timer` in
  `infra/vps/provision.sh`: as `tradearena`, every 30 s, fetches, reports, fast-forwards,
  rebuilds, waits for API + agent health, resets and rebuilds the previous commit on failure,
  alerts the result. `server.sh deployer` shows what it did.

### Added (go-live step 4b: Prometheus + Grafana)
- Compose profile `monitoring` (started when `.env` sets `GRAFANA_ADMIN_PASSWORD`):
  Prometheus 3.17 (30 d / 4 GB), Grafana 13 on 127.0.0.1:3000 with a provisioned
  TradeArena dashboard, node / Postgres / Redis exporters.
- `engine/agents/metrics`: read-only exporter (no keys) of every number in the agents'
  heartbeats, positions, wallet, kill switch, intents, fills, feed age, alerts, deploys; and
  a bridge that sends Prometheus alerts (`infra/monitoring/rules.yml`: agent down, stale
  feed, errors, disk > 80 %, memory, CPU, Postgres / Redis down, deployer silent) through
  the Alert agent.

### Changed
- `scripts/server.sh` (and the deployer) start the Cloudflare tunnel only when `.env` has
  `TUNNEL_TOKEN` (before, `cloudflared` restarted forever without one).
- PLAN.md §9 / §11: hosting is the Indian VPS; deploys are pull-based from the app.

### Fixed (server setup)
- A candle resolution Delta does not offer in `MD_CANDLE_RESOLUTIONS` (e.g. `10m`, or a
  typo) is now dropped with an error log instead of stopping the Market Data agent; the
  chart builds such timeframes from smaller stored candles.
- `backfill_candles` (default, resume) now fetches every candle missing in the window,
  older history included; before, it only continued after the newest stored candle, so a
  fresh server with 24 h stored needed `--no-resume`. Unsupported resolutions are skipped
  with a message.

### Added (go-live step 3-4: live server tooling)
- Live mode in the app: a permanent red **LIVE · REAL MONEY** bar and a LIVE badge when the
  API runs against production (`DELTA_ENV=production`, which also needs
  `DELTA_ALLOW_PRODUCTION=true`).
- `scripts/server.sh` for the VPS: up / status / logs / report / kill / update (shows the
  new commits and asks) / backup / down / add-user; refuses a `.env` that is not `chmod
  600`; on production asks you to type LIVE before starting.
- `infra/vps/provision.sh` (Ubuntu 24.04): security updates + unattended upgrades, SSH keys
  only, ufw denying everything in except SSH (optionally from one IP), fail2ban, Docker
  from Docker's repo, a `tradearena` user, and a nightly backup timer.
- `infra/vps/backup.sh`: pg_dump + `.env`, encrypted with restic to off-site storage
  (B2/S3), keeps 14 daily / 8 weekly / 12 monthly, verifies a sample.
- `docs/SERVER_RUNBOOK.md`: provision → app → `.env` → Cloudflare Tunnel + Access for
  `tradearena.co.in` → backups and a restore test → testnet dress rehearsal and failure
  drills → switch to live → everyday use → incident steps. CI shellchecks `infra/vps/*.sh`.
- Data retention was already in place (Timescale: ticks and mark prices 1 year, order-book
  snapshots 30 days, compression after 3-7 days; candles kept).

### Added (self-healing market data)
- **Candle repair**: every 5 minutes the Market Data agent looks back 24 hours and fetches
  every missing candle (all symbols, resolutions, mark and trade) from REST, whatever made
  the gap (sleep, a stalled socket, a restart). A range REST has nothing for is not asked
  again for an hour. (The old check only looked at the last 3 candles.)
- **Sleep / stall detection**: a watchdog compares wall-clock and monotonic time every 5 s;
  a jump (the machine slept) forces both WebSockets to reconnect and repairs at once.
- **Feed-down alerts**: a feed down for 2 minutes raises an alert, critical for the account
  feed (fills, orders), with the reason (e.g. "auth failed: ip_not_whitelisted..."), and
  "feed back" when it recovers. Previously the account feed could stay down for hours
  silently (as on 2026-12-12 after a key change).
- `DeltaWebSocket.force_reconnect()`.

### Fixed (missing fills: dashboard round trips, journal, closed positions)
- Fills were only recorded from the private WebSocket (`v2/user_trades`); any made while
  it was down (key / IP changes, restarts) were never stored, so the Dashboard showed 0
  round trips and the Journal missed trades although equity moved. Reconciliation now
  backfills from `GET /v2/fills` (docs.delta.exchange: start_time in µs, cursor paging):
  the last 30 days on its first run, then about once a minute from the newest stored fill
  minus 10 minutes. A REST fill matching a stored one (same order, side, size, price,
  within 2 s; the WS and REST ids differ) is skipped. Tested with the fake exchange.

### Added
- Positions: **Recently closed** (last 10 round trips with side, size, entry, exit, gross
  PnL, time held, and the total), linking to the Journal for net results.

### Fixed
- Phones: the order ticket kept its four desktop columns (a wide-screen column rule
  overrode the phone layout), so the page scrolled sideways. The rule now applies to wide
  screens only; on phones the theme picker wraps to a second header row if needed.

### Changed (less clutter on the Trade screen)
- The order ticket sits **under the chart**, laid out across four columns (side / leverage
  / type / prices · size · reduce-only, bracket, TP / SL · costs, Review). The order book
  and recent trades keep the right column. The risk verdict (would pass / would be
  rejected and why, "you will confirm twice") stays visible; costs and the list of checks
  fold under "Costs and all checks".
- Chart controls: **Indicators (n) ▾** menu (Bayesian + OB, EMA 13/20/50/150, RSI 14, mark
  price, your trades) and **Draw ▾** menu (select, trend line, horizontal line, box,
  colours, clear all; the button shows the active tool). A **Delete** button appears when
  a drawing is selected. Reusable `Dropdown` in `web/src/components/ui.tsx`.

### Changed (more themes, Black by default)
- Themes: **Black** (new default: true black with neon green / pink / cyan), Dark, Aurora,
  **Ocean** (deep navy and teal), **Sunset** (plum with orange and pink glow) and Light.
  Each has matching chart colours. A theme chosen before stays chosen.

### Added (themes, side on positions)
- **Themes**: Light (new default: white panels on a soft blue-grey canvas), Dark, and
  **Aurora** (deep indigo with neon teal / violet / pink glow and glassy panels). Picker in
  the header, remembered per browser. The chart, its grid, candle colours, the indicator's
  neutral candles, RSI and the backtest chart follow the theme. `web/src/theme.ts`.
- Positions: a **Side** column (LONG · buy / SHORT · sell).

### Fixed
- Order review is now a snapshot: with the automatic SL/TP following the live price, the
  order could change while the review dialog was open, so what was placed could differ
  from what was shown, and a large order could miss its second confirmation. The dialog
  now places exactly the order shown when Review was clicked, re-prices that exact order,
  and decides "large" from the preview or a local estimate.

### Added (SL / TP on positions)
- Positions table: **SL** and **TP** columns with each level's distance from the mark. They
  come from the position's open orders on the other side: bracket legs
  (`stop_order_type` `stop_loss_order` / `take_profit_order`, per docs.delta.exchange),
  reduce-only stops (losing side = SL, winning side = TP) and reduce-only limit exits; the
  nearest of each is shown. A position without a stop shows **none** in amber. Also on the
  Trade screen's Positions tab. `protection()` in `web/src/calc.ts` (tested).

### Changed (manual orders get the default SL/TP)
- Order ticket: **Bracket (TP / SL) starts ticked.** The stop-loss sits at the Risk page's
  default distance from the entry (following the live price for market orders) until you
  type one; the take-profit follows the stop at the Risk page ratio until you type one.
  "Stop-loss at the default" puts both back on automatic. Untick to send without a bracket
  (Risk refuses that when "every new order needs a stop-loss" is on). Reduce-only orders
  never carry a bracket (the box is disabled). The review shows the SL and TP before you
  confirm.

### Added (go-live step 2: stop-loss and take-profit defaults)
- Risk page, **Stop-loss and take-profit**: "Risk : Reward" boxes (1 : 2, 2 : 10 = 1 : 5...),
  **default stop-loss distance** (% from the entry), and "add these to TradingView entries"
  (on by default), with a worked example and a warning when the stop is wider than the
  liquidation distance at 100x.
- TradingView entries without their own stop-loss / take-profit now get them from those
  defaults, priced from the latest mark (a stop sent in the alert is kept; the take-profit
  follows the ratio). The webhook Log shows the prices.
- Order ticket: the automatic take-profit uses the Risk page ratio (changeable per ticket),
  and a "Stop-loss at the default x%" button.
- Live defaults: 1:2 and a 0.25% stop (inside the ~0.5% liquidation distance at 100x).
- `engine/common/trading/brackets.py` (tested).

### Added (go-live plan, step 1: live safety rules)
- `docs/GO_LIVE_PLAN.md`: servers (Mac = testnet, one Mumbai EC2 = live only), size and
  cost estimate, build steps, go-live order and what the owner decides and does.
- Risk rule **stop-loss required** (`require_stop_loss`): an order that adds risk is
  rejected without a bracket stop-loss on the protective side of its price. Closes,
  modifies and strategy-runner entries (which place their own exchange stop) are exempt.
  Off on testnet; turning it off needs a code. A checkbox on the Risk page.
- **Live defaults** when `DELTA_ENV=production`: order size 50, 2,500 USD per order and
  position, 5,000 USD exposure, 10x leverage, 50 USD daily loss, price band 2%, 10
  orders/min, stop-loss required; owner overrides (with a code) still win. Testnet is
  unchanged.

### Added (chart drawings)
- Drawing tools on the chart: trend line (two clicks), horizontal line (one click, with its
  price label) and box (two corners), five colours. Click a drawing to select it (handles
  show); pick a colour to recolour it; Delete key or button removes it; Esc cancels; "Clear
  all" asks first. Drawings are anchored to time and price, so they stay put across
  timeframes, and are saved per symbol in this browser. Uses the chart element's own
  pointer events so lines can start or end in the empty space beyond the candles.
  `web/src/indicator/drawings.ts` (tested).

### Changed (clearer RSI, lighter theme)
- RSI pane: fixed 0-100 scale, faint 30-70 band, red fill above 70 (overbought) and green
  fill below 30 (oversold), the line coloured by zone, labelled 70/30 levels and a 50
  midline, plus a live readout next to the switch ("72.4 · overbought").
- Lighter dark theme (background, panels, lines, chart background and grid): less
  black, still dark.

### Added (mindset strip)
- A slow scrolling strip under the header with trading-psychology reminders. It leads with
  what fits the moment: a break after 3 losses in a row or a day down 3%+, half size after
  2 losses, "same lot" after a winning streak, protect a green day, let the stop and target
  work on an open position. Then general discipline lines (rotated through the day). Tinted
  by mood, pauses on hover, still for "reduce motion", hideable ("Show mindset tips"
  brings it back). `web/src/mindset.ts` (tested).

### Added (lots, risk sizing, 1:2 targets)
- Order ticket: a **lot** per symbol (e.g. 500 contracts; remembered in this browser).
  Sizes from margin, % of margin and risk round down to whole lots; −/+ buttons step one
  lot; a size off the lot is flagged.
- **Risk $** sizing: enter the USD you accept to lose at the stop-loss; the size follows the
  stop and the entry, in whole lots.
- **Take-profit at 1:R from the stop** (default 1:2, remembered): the take-profit follows the
  stop and the live entry until you type one by hand. The ticket shows the reward:risk
  before and **after round-trip fees** and warns when fees take a quarter or more of it
  (at 100x with tight stops they often do).
- Risk page: a **"100x, 500-contract lots"** preset that loads limits for review (max
  leverage 100, order size 2,000, order notional 100k, position 120k, exposure and the
  crypto group 150k, liquidation-distance minimum 0.25%). Saving still asks for a code.

### Added (trades on the chart)
- The chart shows your journal trades: an L/S arrow at the entry, a dot labelled with the
  net result at the exit, and a dashed line between them (green win, red loss): two marks
  per trade instead of one per fill. "My trades" switch: trades (default) / every fill /
  hide (remembered per browser). `web/src/indicator/trades.ts` (tested).

### Changed (Pine script)
- `docs/tradingview/delta-btc.pine` is now in the repo. Exit alerts fire once per trade:
  only after a go LONG / go SHORT alert, on the first bar of the order-block stall (they
  re-fired every bar while price stayed in the zone). Logging shows the exits and the
  alert-side position.

### Added (trade journal)
- **Journal** page (sidebar): every trade from opening to flat, explained in plain words:
  what opened it (you, a TradingView alert with its message, a strategy, or an order placed
  outside the app), how the entry filled against the mark at the request (or how long a
  limit rested), leverage and margin, the bracket, the best and worst price while open,
  what closed it (stop-loss, take-profit, alert, you, kill switch, liquidation), gross and
  net PnL (fees estimated), ROE on margin and R. A timeline of each step, a few factual
  "worth a look" observations (winner turned loser, no stop, profit given back, slippage,
  fees vs profit), and totals (win rate, net, average R) with symbol/status filters.
- Your notes per trade: free text, quick tags and a 1-5 rating (`journal_notes`, migration
  0010; audited as `journal.note`).
- `GET /journal?symbol=&limit=`, `PUT /journal/{key}/note`; logic in
  `engine/common/trading/journal.py` (tested).

### Fixed
- Pages could keep showing a position or order for up to 15 s after it changed: the change
  signal can arrive before Reconciliation has stored the change, so the page re-read old
  data. Pages now read once more 1.5 s after a change signal (this was also the cause of an
  occasionally failing webhook e2e test).

### Added (leverage-driven ticket)
- The order ticket works from the leverage: size in contracts or in USD of margin (turned
  into contracts at the current leverage, leaving room for the fee), 10/25/50/75/100 % of
  available margin, and a live summary (leverage, notional, margin required, available
  margin, fee, liquidation estimate and its distance), flagged red when margin is short.
- Bracket TP / SL by return on margin: type "+ROE %" / "-ROE %" and the price is set (at
  10x, +20% ROE = +2% move), or type a price and see the PnL and ROE; warns when a stop is
  past the liquidation price.
- Leverage button in the ticket opens presets (1x-100x up to Delta's max; above your Risk
  limit disabled) with the move that uses up the margin and the liquidation distance.
- `GET /market/quote/{symbol}` adds `available_margin`, `equity`, `settling_asset` (latest
  wallet snapshot) and `risk_max_leverage`. Maths in `web/src/calc.ts` (tested).

### Changed (TradeArena look)
- The app is now called **TradeArena**, with a new logo (an "A" drawn as a rising chart,
  candles for its crossbar, over arena tiers): header, login, browser tab, installed-app
  icons (`web/public/icon*.png`, `icon.svg`), manifest and push-notification fallback title.
- Navigation moved to a vertical sidebar with icons; collapses to icons only (remembered per
  browser; starts collapsed on windows narrower than 1400 px). Phones keep a scrolling strip
  under the header. Refreshed palette (teal/blue brand gradient), softer cards.
- Strategy runner health now carries `ts`, so the Dashboard shows it as running instead of
  "stale".

### Changed (one trading screen)
- Trade and Charts merged into one exchange-style screen; the Charts tab is gone (old
  `/charts` links open Trade; backtests were already on Strategies). Layout: a market strip
  (symbol, mark, 24h change/high/low/volume, last, bid/ask, funding with countdown, leverage)
  on top; chart | order book + recent trades | order ticket with the cost/risk preview; and
  Positions / Open orders / Fills / Order history tabs below. Uses the whole window width.
  Clicking an order-book level fills the limit price (switching to a limit order). Orders
  still go through the review dialog and Risk -> Execution; there is no one-click trading.
- `GET /market/trades/{symbol}?limit=` (recent public trades, aggressor side) and
  `high_24h` / `low_24h` (mark) / `volume_24h` on `GET /market/quote/{symbol}`.
- On phones the dead-man badge shortens to "Dead-man ✓/✗".

### Added (dead-man status in the app)
- Header badge: "Dead-man on" (green), "Dead-man failing: <reason>" (red, e.g. "IP not
  whitelisted on the trade key" / "wrong trade API secret"), "Execution not responding" or
  "Trading off". It links to the Dashboard, where the Execution agent card shows the full
  Delta error (for phones, which have no hover text).
- Execution's health report now carries `deadman_error` (last registration failure, cleared
  on success). The live stream now also reports the strategy runner's health, which the
  Dashboard already listed.

### Added (key diagnostics)
- `bash scripts/local.sh keycheck` (`engine/scripts/keycheck.py`): for "Signature Mismatch",
  shows each key/secret's length and any whitespace, quotes, `$` or other stray characters,
  both as `.env` has them and as the execution container receives them. Never prints a
  secret; no network calls.

### Changed (alerts)
- "Dead-man switch registration failed" is retried every few seconds by Execution; the alert
  now goes out at most once per 15 minutes (it was every minute, which got ntfy to answer
  HTTP 429).

### Added (trade screen)
- Trade page laid out like an exchange terminal: the chart (with EMAs, RSI and the
  indicator) on the left, market info + order ticket + cost preview on the right, and
  Positions / Open orders tabs with a live order book below. The ticket still goes through
  review and Risk -> Execution as before.
- `GET /market/book/{symbol}?depth=` (1-50, default 10): the latest stored order-book
  snapshot from the market-data feed; empty lists when none has been stored yet.

### Added (strategy research)
- `engine/strategies/` (series helpers, the Bayesian + OB indicator in Python with a parity
  test against the chart's port, market structure, the multi-timeframe strategy) and
  `engine/backtest/` (simulator with maker/taker fees + GST, slippage, limit entries,
  trailing stops; report with in/out-of-sample splits); `engine/scripts/backtest_mtf.py`.
  Findings in `docs/strategies/mtf_trend.md`: on 180 days of testnet mark prices the 1h trend
  did not predict; a 4h trend + 7m pullback with a trailing stop was modestly positive on
  BTC and ETH after costs (not yet traded).

### Added (chart indicator)
- Charts: the owner's TradingView indicator "VJ_Bayesian + OB TP" ported to the app
  (`web/src/indicator/`): trend-coloured candles, filtered LONG/SHORT entries, raw threshold
  crosses, order-block zones and take-profit marks, and the probability-of-up-trend table. Same
  inputs and defaults as the Pine script, editable in an "Indicator settings" panel and saved
  on the server as strategy `vj_bayes_ob` (`PUT /strategies/{name}/params`; free while the
  strategy is research/backtested, step-up once it is paper or live). View only: it places no
  orders.
- Chart timeframes 1m, 3m, 5m, 7m, 10m, 15m, 30m, 1h, 2h, 4h, 1d. Ones the market data agent
  does not store are built from the largest stored resolution that divides them, aligned to
  midnight UTC like TradingView (7m bars restart at 00:00). `/market/candles` allows up to
  5000 bars; the chart loads 3000 (the indicator needs ~1500 to warm up) and says when there
  is less history.
- `E2E_SEED_MINUTES` for the e2e server, to look at the chart with more history.

### Added (TradingView webhooks)
- `POST /inbound/tradingview/{id}`: a TradingView alert (JSON message) places, closes or
  cancels orders as an intent with origin `webhook:<name>` → Risk → Execution. Guards:
  TradingView's source IPs (`WEBHOOK_ALLOWED_IPS`), unguessable URL id, a secret in the
  message (hash stored), per-webhook symbol allowlist and max size, `WEBHOOK_RATE_PER_MIN`,
  dedupe on the message `id`, 4 KB limit, unknown fields refused. Answers 202 at once
  (TradingView gives up after 3 s).
- Webhook management (`/webhooks`, step-up to create, enable, widen or rotate; disabling and
  deleting never need it) and a delivery log; app: Settings → TradingView webhooks shows the
  URL and message to paste into TradingView. Refused deliveries raise an important alert.
- Migration `0004_webhooks.sql` (webhooks, webhook_deliveries). Alert agent uses a
  publisher's `title` for kinds it has no title for.
- `docs/tradingview-webhooks.md`: Cloudflare Access bypass for TradingView's IPs on that
  path only, making the webhook, the TradingView alert, message fields and checks.

### Added (daily summary, roadmap)
- Alert agent: a daily summary at `ALERT_DAILY_SUMMARY_UTC` (default 15:30 UTC = 21:00 IST):
  equity change, fills by source (manual / TradingView / each strategy), webhook alerts
  accepted vs refused, strategy entries/exits/skips, orders refused by Risk, open positions,
  kill switch; sent once a day (the alert log prevents repeats after a restart).
- `docs/ROADMAP.md`: what is left, in order (testing, next builds, real-money gates,
  production hosting, known limitations).

### Added (strategy runner)
- `engine/agents/strategy_runner` (compose service in the trading profile; `trading-up`
  starts it): trades `mtf_trend` / `ob_bands` from the app when started. Entry on the closed
  bar's signal (limit or market, sized from equity, risk %, stop distance and contract value,
  capped), a reduce-only stop-market on the exchange (mark-price trigger) moved for
  break-even / trailing, exits on trend turn / target / time; a refused stop closes the
  position. Restart-safe state (`strategy_state`), activity log (`strategy_events`),
  important alerts on entries and exits. Migration 0009.
- Strategies page: status per strategy (flat / entry / long or short with stop), Start and
  Pause (pausing never asks for a code; starting does), Activity log; one strategy per symbol
  (409 otherwise). `GET /strategies` adds `run`; `GET /strategies/{name}/events`.

### Added (chart studies, ticket warning)
- Charts: EMA 13 / 20 / 50 / 150 (yellow, teal, orange, purple) and RSI 14 in its own pane
  (70/30 lines), each switchable; computed like TradingView's ta.ema / ta.rsi; the choice is
  remembered in the browser.
- Trade ticket review shows what the order does to your position ("Opens long 1", "Closes
  your long 1 and opens short 1"), with a warning when it adds to a position.

### Changed
- One kill switch: the header button (on every page); the dashboard card is gone.

### Added (webhook target actions)
- Webhook actions `long`/`short` ("hold this position": the app compares it with the
  position, resting orders and in-flight intents and sends only what is missing, closing the
  other side first; repeats do nothing) and `exit_long`/`exit_short` (close only that side).
  For TradingView `alertcondition()` alerts, which fire reliably where script `alert()` calls
  did not on the owner's account; guide in docs/tradingview-webhooks.md.

### Added (webhook ping)
- Webhook action `ping`: authenticated and logged like an order ("accepted: ping"), trades
  nothing; for checking that TradingView alerts reach the app.

### Added (webhook guard rails)
- Repeated TradingView alerts (e.g. a test alert set to "once per minute") placed several
  buys in a row. Each webhook now has a **max position** (refuses a buy/sell that would take
  the position past it, counting the position, resting orders and in-flight intents) and a
  **cooldown** between accepted entries (atomic in Redis; default 60 s). Closes, cancels and
  reduce-only orders are never blocked; an exact repeat is still a replay. Migration 0008
  (existing webhooks: max position = max size). Webhooks page: new fields and *Edit limits*.
- Charts: fills on the same bar and side are one marker with total size and average price.

### Added (backtests from the app)
- Strategies page → Backtests: pick a strategy, symbol, period (30–365 days), mark or traded
  prices and risk, run on the 1m candles stored on the server, and see the summary (whole
  period, first two thirds, last third, per setup and side), equity curve, months and trades;
  previous runs are kept. `POST /backtests` (202, runs in a worker thread, one at a time per
  user, uses the strategy's saved settings validated like a save), `GET /backtests`,
  `GET /backtests/{id}`; migration 0007 (`backtests`). Places no orders.
- `engine/backtest/run.py` shared by the API and the command line.

### Fixed (backtests)
- `backtest_mtf --params '{"ltf_minutes": 15}'` was silently run on 7m (an unset `--ltf`
  overwrote it); regression test added. Research numbers were not affected.

### Added (order-block bands)
- Charts: order-block zones drawn as filled bands (a Lightweight Charts series primitive,
  `web/src/indicator/bands.ts`), in the Pine script's colours, instead of two lines.
- Strategy setup `ob_retest` (trade the retest of the newest unbroken band in the trend) and
  `trend_source` (4h filter or the Bayesian indicator on the entry timeframe); the Python
  indicator now reports the active demand/supply band per bar. New strategy `ob_bands`
  (migration 0006): Bayesian trend on 15m + band retests; backtest in
  `docs/strategies/mtf_trend.md` (positive on BTC and ETH in both halves; 7m lost money).

### Added (strategy settings)
- Strategies page: a Settings box per strategy. `mtf_trend` gets a form (market & size,
  timeframes 1h/4h and 3/5/7/15m, trend filter, setups, entries & exits) defined and
  validated on the server (`engine/strategies/registry.py`; `GET /strategies` returns each
  strategy's schema and defaults; `PUT /strategies/{name}/params` rejects unknown keys,
  out-of-range values and inconsistent EMAs). `vj_bayes_ob` shows the chart's indicator
  panel. `MtfParams` gains `symbol` (default ETHUSD, apart from the TradingView BTCUSD
  alerts), `risk_pct` (0.5) and `max_contracts` (50).

### Fixed
- Strategies tab was empty: migration `0005_strategy_registry.sql` registers `vj_bayes_ob`
  (chart indicator) and `mtf_trend` (backtested) with descriptions; `GET /strategies` adds
  `has_runner`, and the board hides Start/Pause for strategies nothing runs yet.
- Charts lag: live ticks now only move the last candle; the indicator runs in a Web Worker
  and recalculates when a bar starts, settings change, or every 15 s; built timeframes (7m…)
  fold live 1m candles in at once instead of re-reading. On phones the indicator table shows
  only the probability line.
- Phone install behind Cloudflare Access: the manifest is now fetched with cookies
  (`crossorigin="use-credentials"`); without them Access redirected it and Chrome offered no
  "Install app". The SVG icon is no longer in the manifest (Chrome failed to load it there;
  the PNG icons are used).
- Tunnel: cloudflared 2024.12.2 was past Cloudflare's one-year support window; now
  2026.8.1. `TUNNEL_TRANSPORT_PROTOCOL` (auto | http2) for connections that keep dropping.
- Risk page: after a save the form briefly showed the old limits (caught by CI).


### Changed
- Alerts: Mattermost incoming webhook replaces the Telegram bot (`MATTERMOST_WEBHOOK_URL`;
  Slack-compatible, so a Slack webhook URL also works). `TELEGRAM_*` settings removed.
- Alerts: ntfy replaces Pushover (`NTFY_URL`, `NTFY_TOPIC`, optional `NTFY_TOKEN`), so every
  channel is free. Important alerts go to ntfy at priority 4, critical at 5 (urgent). ntfy does
  not repeat until acknowledged as Pushover's emergency mode did. `PUSHOVER_*` removed;
  `python -m api.admin ntfy-topic` makes a long random topic name.

## [0.5.0] Phase 5: web + phone UI, 2026-12-10 (built and tested; acceptance on demo pending)

### Added
- `web/`: Vite + React + TypeScript PWA, built to static files and served by the API at
  `/app/` on the same origin (PLAN.md §7 notes say why this replaces Next.js). Screens:
  dashboard (equity and PnL, positions, agent health, alerts, risk rejections, kill switch),
  trade ticket (all order types, bracket, post-only, reduce-only, TIF, leverage, live cost and
  risk preview, two-step confirm above the step-up threshold), positions (live PnL, liq.
  distance, close 25/50/75/100%, close all), open orders (modify, cancel, cancel all),
  history (orders, fills with estimated fee and slippage, closed positions, requests; filters;
  CSV), charts (Lightweight Charts with fills, order and position lines, live candles),
  strategies board (Phase 6 placeholder), risk limits, audit log, settings (passkeys, devices,
  sessions, Web Push, test alerts, alert history). TESTNET badge always visible.
- Step-up prompt: a `403 step_up_required` opens a code/passkey dialog and retries the same
  request with the same Idempotency-Key; a `401` refreshes the session once. Idle lock that
  unlocks only with a real server step-up. Tokens stay in httpOnly cookies (nothing in
  localStorage).
- PWA: manifest and icons, install on Android/iPhone, service worker at `/app/sw.js` for Web
  Push only (no caching; lock-screen text is title + severity).
- API: `GET /app-config`, `GET /market/products`, `GET /market/quote/{symbol}`,
  `GET /market/candles`, `POST /orders/preview` (notional, margin, fee, approximate liquidation
  price, step-up needed, Risk dry-run; creates nothing), `GET /alerts`,
  `DELETE /auth/passkeys/{id}` (step-up), `GET/DELETE /auth/devices[/{id}]`,
  `GET/DELETE /auth/sessions[/{id}]`; `/fills` gains `origin` filter, `fee_est`, `slippage`;
  `/positions/closed` gains `until` and `symbol`; order history shows `paid_commission`.
- `WS /stream`: mark prices (at most one per symbol per second) and candles for a symbol and
  resolution the client subscribes to.
- `python -m api.admin list-devices NAME` and `enable-device ID`.
- Tests: pytest for the new endpoints and stream events; vitest for client logic; Playwright
  e2e (desktop, Android and iPhone viewports) against the real API with the real Risk,
  Execution and Reconciliation agents and a fake exchange (`api/tests/e2e_server.py`).
- CI: `web` job (eslint, tsc, vitest, npm audit, build, Playwright e2e) and `image` job
  (Docker build including the web app). The engine Dockerfile has a Node build stage; Node is
  not in the final image.
- `docs/phase5-acceptance.md`.

### Changed
- `/` now redirects to `/app/`; `local.sh control-up` prints the web app address. `/ui` stays.
- JSON columns (`raw`, `params`, `before`/`after`, alert `channels`, ...) are returned as JSON
  objects by the API instead of JSON-encoded strings.

### Fixed
- Closed positions on inverse products were computed as vanilla (the product's `raw` JSON was
  read as a string, so `contract_type` was never found).
- `WS /stream`: a binary frame from the client silently stopped the receiver.
- The products view could come up empty because `raw` arrived as text.

### Findings
- Delta's `v2/user_trades` fill feed has no commission field, so fees on fills are estimated
  from the product's maker/taker rate; order history shows Delta's `paid_commission`.
- Funding per closed position is not tracked yet (shown as —).

## [0.4.0] Phase 4: Control API and Alert agent, 2026-12-10 (built and tested; acceptance on demo pending)

### Added
- `api/`: FastAPI control API. Login with TOTP (single-use codes, lockout after 5 failures)
  or passkeys (WebAuthn); opaque sessions (15 min idle, 12 h max) with rotating refresh
  cookies and reuse detection; httpOnly Secure SameSite=Strict cookies; step-up (5 min) for
  large orders, leverage, raising risk limits, strategy state, releasing the kill switch and
  adding a passkey. Activating the kill switch never needs step-up.
- All PLAN.md §6 endpoints. Order actions become intents (Risk -> Execution); the API holds no
  Delta keys. Idempotency-Key and Origin required on every change; 10 order actions/min per
  user; new-device login alert; every change audited.
- `WS /stream`: snapshot, live orders/positions/fills/outcomes/alerts, agent health.
- Closed positions and realized PnL derived from fills (`engine/common/trading/pnl.py`).
- `/ui`: minimal page for login, passkeys, Web Push opt-in, test alerts and the kill switch.
- `python -m api.admin`: add-user, reset-totp, revoke-sessions, disable/enable-user,
  list-users, vapid.
- Alert agent: Telegram, Web Push (VAPID), Pushover emergency priority, Healthchecks.io
  heartbeat; severity routing, dedupe, agent-down detection, liquidation-risk and forced
  liquidation alerts, `alert_log`.
- `engine/db/migrations/0003_control_api.sql`: users, webauthn_credentials, auth_challenges,
  devices, sessions, api_idempotency, strategies, push_subscriptions, alert_log.
- Compose services `api` and `alerts` (profile `control`) and `cloudflared` (profile
  `tunnel`); `local.sh` control-up/down, add-user, admin, tunnel-up/down.
  Non-Delta secrets are now blanked per service too: alert tokens reach only `alerts`, the
  tunnel token only `cloudflared`.
- `docs/phase4-acceptance.md`.

### Phase 3 acceptance on demo.delta.exchange: PASS (2026-12-10)
- Place, modify, cancel, market buy and close via the CLI: all `done`, matching the exchange.
- Double-submit with the same `--key`: one intent, one order.
- Over-limit (1000 contracts) and fat-finger (24% from mark) orders rejected with reasons,
  nothing sent.
- Dead-man: trading agents stopped with an order resting; Delta cancelled it after the TTL.
- Kill switch: position closed, resting order cancelled (after the fix below), new orders
  rejected with `kill_switch` until released.
- Ran alongside the Phase 2 24 h run without restarting the market data agent.

### Findings from the live demo API
- Order `created_at`/`updated_at` are ISO 8601, not the µs strings shown in the docs.
- `DELETE /v2/orders/all` without a filter answers success but leaves orders open.
- Market orders come back with a protective `limit_price` set by Delta (about 2x the price
  for buys, 0.9x for sells); they still fill at market.
- `POST /v2/heartbeat/create` with impact `contracts` works as documented.

### Fixed
- First live order on demo: the order was placed, but recording it failed because the live
  API returns order timestamps as ISO 8601 (`2026-12-10T12:34:31Z`), not the µs strings shown
  in the docs. The intent stayed `submitting` and was retried every 30 s (lookups only, never
  resent). Timestamps now accept both formats; a DB recording error can no longer strand an
  intent that the exchange accepted (reconciliation repairs the row); one bad stream entry no
  longer blocks the others. The fake exchange now returns ISO timestamps.
- Kill switch on demo left a resting order open: `DELETE /v2/orders/all` without a filter
  answered success but cancelled nothing (the per-product form works). Kill, close-all,
  cancel-all and the local dead-man now verify with the exchange: re-read open orders, cancel
  per product, then one by one; the kill is only reported flat when the exchange shows no
  open orders and no positions. The fake exchange reproduces the no-op.

## [0.3.0] Phase 3: Risk, Execution, Reconciliation, 2026-12-10

### Added
- `engine/db/migrations/0002_trading.sql`: order_intents, orders, order_events, fills,
  positions, wallet_snapshots, risk_limits, kill_switch, and an append-only audit_log
  (UPDATE, DELETE and TRUNCATE are refused by trigger).
- `engine.common.trading`: intent models (market, limit, stop-market/limit, take-profit,
  trailing, bracket TP/SL, post-only, reduce-only, GTC/IOC; modify, cancel, cancel-all, close,
  close-all, leverage), idempotent intent store with single-winner status transitions, Delta
  order bodies (prices rounded to tick), risk limits (defaults + audited DB overrides), kill
  switch, audit helper, state projection.
- Pure risk engine: max order size and notional, max position per symbol (counting open
  orders and in-flight approvals), total exposure, correlated-group exposure, leverage, daily
  loss, open-order count, order rate, liquidation distance, fat-finger band, stale or missing
  mark price, product state. Fails closed; cancels and reduce-only closes always pass,
  including under the kill switch.
- Risk agent (no keys): consumer group on `trade.intents`, sweep for lost messages, reasons
  stored on the intent and in the audit log.
- Execution agent (only holder of the trade key): single submit per intent; on an uncertain
  outcome looks the order up by client order ID and never resends; crash recovery for intents
  left `submitting`; kill = cancel all + reduce-only flatten with retries; Delta heartbeat
  dead-man (`cancel_orders`, TTL 30 s) plus a local cancel-all when the bus is lost.
- Reconciliation agent (read key): projects the private WS into orders/positions/fills,
  compares with REST every 5 s, records `external` orders, fetches final states, stores wallet
  snapshots, settles `unknown` intents, alerts on mismatch and fires the kill switch on a
  persistent one.
- `DeltaClient`: order, edit, cancel, cancel-all, leverage, order lookup (by id and client
  order ID), heartbeat create/ack. Same guards: withdrawal paths refused, writes need the
  trade key. `RedisBus`: consumer groups with reclaim of stale entries.
- Trading CLI `python -m engine.scripts.trade` (`bash scripts/local.sh trade ...`), plus
  `local.sh trading-up | trading-down | kill`.
- Compose services `risk`, `execution`, `reconciliation` (profile `trading`). Each service
  only receives the keys it needs; the trade key is blank everywhere except execution.
- Fake Delta exchange for tests (`engine/tests/fakes/fake_delta.py`) with fault injection.
- `docs/phase3-acceptance.md`.

### Findings from the docs
- `client_order_id` is at most 32 characters and unique only among open orders, so it cannot
  by itself stop a resend after the first order filled; hence lookup-before-resend, never
  resend.
- Delta's wallet `balance` excludes unrealized PnL; equity for the daily-loss limit adds the
  unrealized PnL of open positions.
- Heartbeat (dead-man) API: `POST /v2/heartbeat/create` (impact `contracts` needs
  `contract_types`), `POST /v2/heartbeat` with `ttl` in ms (0 disables).

### Verification
- 169 tests pass (unit + integration on local Postgres 16 and Redis), including end-to-end
  runs of the real CLI → Risk → Execution → Reconciliation against the fake exchange: place,
  modify, cancel, close; triple concurrent double-submit sends one order; over-limit and
  fat-finger rejected with reasons; kill flattens and blocks; dead-man cancels when acks stop;
  lost responses recovered by lookup without resend.
- Not yet run: the demo acceptance run (needs your trade key and an Indian IP). See
  `docs/phase3-acceptance.md`.

## [0.2.0] Phase 2: Market data, 2026-12-10

### Added
- `engine.common.delta.ws`: WebSocket client for the public and private feeds. It enables the
  server heartbeat and reconnects if nothing arrives for 35 s, signs `key-auth`, re-subscribes
  after every reconnect, backs off with jitter, caps reconnects below Delta's 150 per 5 min per
  IP limit, waits 7 min after an HTTP 429 handshake, and runs an `on_connected` hook (REST
  resync) before reading further messages.
- `engine.common.marketdata`: typed events and parsers for ticker, ob_l1, trades, mark_price,
  candlesticks, funding_rate, product_updates, system_status, orders, positions, margins and
  v2/user_trades. A local order book from `ob_updates` checks the sequence and Delta's CRC32
  checksum on every message. A candle tracker, a Postgres store (batched, idempotent),
  candle backfill and REST verification, and data-quality report helpers.
- `engine.common.bus`: Redis Streams publisher (capped streams) and agent health keys.
- `engine/db/migrations/0001_market_data.sql` + migrator: products, candles, ticks,
  orderbook_snapshots, mark_prices, funding_rates, data_gaps, system_events. With
  TimescaleDB it also sets up hypertables, compression and retention; plain Postgres works too.
- Market Data agent (`python -m engine.agents.market_data`): stores and publishes all feeds,
  records outages and book desyncs in `data_gaps`, backfills candles after an outage, verifies
  recent candles against REST every minute, takes a REST snapshot of open orders, positions and
  wallet after each private reconnect, and publishes health every 5 s.
- `scripts/backfill_candles.py` (idempotent, resumable) and `scripts/md_gap_report.py`
  (Phase 2 acceptance report).
- Engine Dockerfile and a `market_data` service in docker compose (non-root, read-only FS).
- CI runs the integration tests against TimescaleDB and Redis service containers.

### Changed
- Rate limits are now verified against the docs: quota 20000 per fixed 5-min window, weights
  3/5/10/25, `X-RATE-LIMIT-RESET` (ms) honoured on 429. Our limiter keeps 10% headroom.
- Product list follows cursor pagination.

### Findings from the docs and the live testnet feed
- Candle messages carry `cst` (candle start, µs). The docs sample omits it.
- The server heartbeat arrived about every 5 s on testnet (docs say 30 s); the 35 s watchdog
  covers both.
- The signature printed in the docs' signing example does not match its own openssl command;
  our signer matches the official client and the live API.
- The last live update of a candle sometimes misses the final trade, so the WS candle can
  differ from REST. REST is treated as authoritative and stored over the WS version.
- Order book resync uses a fresh `ob_updates` snapshot (full depth, sequence and checksum
  checked) instead of the REST L2 endpoint.

### Verification
- 93 unit and integration tests (local Postgres 16 and Redis). Timescale-specific SQL is only
  exercised in CI and by `docker compose`.
- Live run against the testnet public feed (4 min, BTCUSD + ETHUSD): connection cut forcibly at
  90 s, reconnected in 1.7 s, outage recorded and backfilled; every candle that closed while the
  agent ran was stored and matched REST.
- Not yet run: the private feed (needs your key and an Indian IP), and the 24 h acceptance run.
  See `docs/phase2-acceptance.md`.

## [0.1.1] Hosting region

### Changed
- Hosting region moved from AWS ap-northeast-1 (Tokyo) to **ap-south-1 (Mumbai)**:
  Delta India API key IP whitelists only accept Indian IP addresses, so a Tokyo Elastic IP
  cannot be whitelisted. Trade-off: about 70–120 ms added per round trip to the exchange
  (estimate, to be measured). PLAN.md §1, §8, §9, §12 updated; default `AWS_REGION` is now
  `ap-south-1`.

## [0.1.0] Phase 1: Foundations (testnet), 2026-12-10

### Added
- Monorepo layout per PLAN.md §3 (`engine/`, `api/`, `web/`, `infra/`, `docs/`).
- `engine.common.config`: settings; testnet is the default; production needs
  `DELTA_ENV=production` **and** `DELTA_ALLOW_PRODUCTION=true`.
- `engine.common.secrets`: env (local) and AWS Secrets Manager backends; separate read/trade
  keys; only `AGENT_ROLE=execution` can load the trade key.
- `engine.common.logging`: JSON/console logging with masking of registered secret values,
  api-key/signature/password/token fields and bearer tokens.
- `engine.common.delta`: async REST client (httpx) with request signing, weighted rate
  limiting, GET-only retries with backoff, envelope parsing, and hard guards:
  withdrawal paths always refused; any non-GET call requires the trade key.
- `engine.common.ratelimit`: weighted sliding-window limiter with 429 back-off.
- `engine.common.products`: product cache (id↔symbol, tick size, contract value, price rounding).
- `engine/scripts/phase1_smoke.py` and opt-in `-m testnet` integration tests.
- `infra/docker-compose.yml`: Postgres 16 + TimescaleDB, Redis (password, localhost-only ports).
- gitleaks config + pre-commit, GitHub Actions CI (ruff, mypy strict, pytest, pip-audit, gitleaks).

### Verification notes / open items
- docs.delta.exchange was **not reachable** from the build environment. API details were
  confirmed instead from the official `delta-rest-client` v1.0.14 source:
  base URLs, signing (`METHOD + ts_seconds + path + "?query" + compact_json_body`,
  HMAC-SHA256 hex), headers (`api-key`, `timestamp`, `signature`), response envelope
  (`success`/`result`/`error`) and the read endpoint paths. Tests assert our signer is
  byte-identical to the official one.
- **Still UNVERIFIED, must confirm in docs before Phase 3:** rate-limit quota, window and
  per-endpoint weights (`DELTA_RATE_LIMITS.verified = False`, conservative placeholders);
  the 429 reset header; the signature validity window; products pagination.
- Rate limiter is in-process. Phase 3 needs a Redis-backed shared limiter (same interface).
- Phase 1 acceptance **PASSED** on Delta India testnet (2026-12-10, run locally with a
  read-only key whitelisted to an Indian IP): 703 products, 703 tickers, 4 wallet balances
  (USD, INR, BTC, ETH). The signed wallet call confirms request signing works against the
  live API.

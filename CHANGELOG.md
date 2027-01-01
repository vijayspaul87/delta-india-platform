# Changelog

## [Unreleased]

### Fixed
- Jarvis's view of a fast bitcoin move now reaches the phone and Mattermost, in the same message as the move (so that message can come up to
  `ALERT_JARVIS_WAIT_S`, 90 s, later; the pop-up in the app still comes at once). It was worked out before but never sent, while gold's was.
- The stop of a running STRONG stayed at its first level on the chart (and in Jarvis and the reversal notice) when the paper bot had not taken that
  signal. It is now worked out from the prices, so it moves up as the plan in the alert says.
- The chart could keep an old last price after the phone slept or the connection dropped, because the missed candles were never loaded. They are
  now loaded again when the line is back or you return to the page, and a dead connection is replaced at once.
- **An update or restart no longer touches live orders.** Until now Delta's safety timer kept running while the app restarted, and
  after 30 seconds Delta cancelled every open order, stop-losses included. A planned stop now switches the timer off as its last
  act, so orders and stops stay, and the start switches it on again. After a crash or a lost connection Delta still cancels
  open orders, and an unfinished kill switch keeps the timer on. If Delta does not accept the switch-off you get a critical
  alert to check your stops. After a crash or a lost connection the app now has 60 seconds to come back, not 30 (your choice;
  set in infra/docker-compose.yml, an older `EXEC_...` line in `.env` no longer counts). `server.sh down` leaves orders on Delta too, and says so. The first update that brings this
  still stops the old version, so do that one with no open orders.

### Added
- **Quality trades only, on paper (on by default).** Only STRONG (4h) and Confluence with room open paper trades; OB zones, OB bands, STRONG calm
  month, Claude's ideas and Jarvis's own paper trades wait. Bot -> Overview shows what was held back and whether it would have lost or won, with
  the switch. Live settings and live trades are not touched.
- **Stop alerts for a running STRONG.** The phone and Mattermost say when its stop has passed the entry ("🔒 BTC: the STRONG BUY's stop is now
  48,986.7"), and again each time it has moved as far as the first risk. If you hold the trade, it says where your own stop on Delta is and
  whether to move it. It moves no stop itself.
- **Confirmed STRONG signals (paper test) on the chart and the phone.** A second signal beside STRONG: it watches a STRONG alert and says BUY or
  SELL only once a closed 7m candle agrees (price, EMA 13/20/50/150, RSI), or cancels it. It keeps STRONG's own stop. The chart marks it "✅
  BUY" and shows "🧪 Test: Watching ..." in the top box; the confirmed ones and how they ended go to the phone and Mattermost. The RSI
  level and candle limit are in the chart's Indicators menu. It places no orders. On old prices about as good as STRONG, not proven better
  (docs/strategies/confirm_signal.md).
- **SECOND CHANCE alert: missed a STRONG?** When a STRONG trade is still running, the 1h trend dips and comes back, you get one new BUY or
  SELL with its own stop. It goes to the phone and Mattermost only if you have no live position and no entry order waiting on that symbol;
  if you are in already, it stays in the app. Once per STRONG, graded like the others, and shown in the box at the top of the chart. On
  old prices it did about as well as the STRONG itself; it is not proven.
- **Reversal notice.** When a 4h candle closes with the trend against a STRONG trade that is still running, you get one message on the
  phone and Mattermost: how the trade stands, its stop, and that the app keeps it until that stop is hit. It closes and opens nothing. The
  box at the top of the chart shows it too, and Jarvis knows it ("trade box on bitcoin").
- **One signal on the chart.** Every device now starts with only the running STRONG or PROBABLE trade: one arrow, its entry,
  stop and target. The smart money marks, old ideas, zones, patterns and auto lines are switched off, not removed: the chip
  **One signal** (or "show everything" to Jarvis) brings back the layers you had; "hide the noise" cleans the chart again. Your own
  trades and drawings always stay, and so do the EMAs and the RSI.
- **The box at the top gives the same answer as the alert.** It says BUY, SELL or WAIT from the running trade and how many points it
  made, and "Late to start now" with the distance to its stop. Before, it judged the trend by itself and could say WAIT during a BUY.
- **One direction at a time.** A PROBABLE against a running STRONG (4h) trade stays in the app: no alert, no box. It is still graded.
- **The trade box on the charts.** The newest STRONG or PROBABLE alert that is still running is drawn on every timeframe as on the
  Mattermost picture: green = what it can make, red = what it can lose, with entry, stop and target in price and points (before
  fees). STRONG has no target, so its green goes up to where the stop starts to follow and an arrow says let it run; once the
  stop has passed the entry, the part it keeps is green. A WAIT gets no box, and the box goes when the trade is over. Switch:
  "Trade box" in the chart's Show list (on from the start). It replaces that alert's own thin lines. Jarvis: `trade_box`
  (read) and "show / hide the trade box" (saying or typing "hide ..." now works for every chart layer; it was not understood). New: `GET /market/trade-box`.
- **Only STRONG and PROBABLE alerts** (your choice, on from the start). Your phone and Mattermost now get only the STRONG (4h)
  and PROBABLE (30m) buys and sells and how those ended. PROBABLE is the new name of "STRONG PROBABLE": confluence at 8 of 8,
  or 7 of 8 with an OB idea or a retest, so STRONG always means the 4h alert. Retests are now called RETEST, not PROBABLE. A
  weaker idea kept in the app no longer counts as "already said" and holds back a PROBABLE one. Pullback setups, OB zones,
  weaker confluence, Claude's signal and anything that says WAIT stay in the app (Settings > Alerts, Bot > Ideas) and are graded and learned from as before; they no longer pop up in the app
  either. Fills, stops, bot trades, the kill switch, risk, price, news and server alerts always go out. Both are
  sent to the phone at high urgency, so a sleeping phone gets it at once. The switch is in Settings > Alerts, with what
  was kept back in 7 days. Jarvis: `phone_alerts` (read), `strong_alerts_only` (safe, undo), an `all_alerts` card to send
  everything again. Migration 0091.

### Changed
- **7m everywhere, 3m nowhere** (your choice). OB zones and the pullback setup alerts now time their entries on 7m candles, and
  3m is gone from the charts, the Strategies page and Jarvis. A chart panel saved on 3m opens on 7m. Your saved settings
  move by themselves (migration 0090). On 45 days of bitcoin the pullback alerts come half as often (about 9 a day instead
  of 20) with the same result per trade, around zero after fees. OB zones was weaker on 7m than on 3m on bitcoin
  (+0.00R against +0.26R a trade in 2020-23; neither is proven): docs/strategies/ob_zones_7m.md.
- **Trade alerts on Mattermost are now a picture and a few lines.** Each BUY, SELL or WAIT with levels shows the last 60
  candles with entry, stop (red) and target (green) drawn on them; a trade without a fixed target shows an arrow. The
  tables are gone: levels, risk in points, the reason and which checks failed are one line each. Setup alerts now say that
  their stop and target come from the Risk page, not from the chart, and warn when the stop is tight. The picture is drawn
  when you look (engine/common/alertchart.py), from the candles up to the alert; Mattermost's own image proxy fetches it
  inside the server, for signed-in readers only, so nothing new is on the internet. Needs `MATTERMOST_SITE_URL` in `.env`
  (already used by Mattermost); without it the alerts come without pictures. Jarvis: `entry_setup`. New package: resvg-py.
- **Alerts say BUY, SELL or WAIT first, everywhere.** The title on Mattermost, the phone and in the app is now the call with its
  levels: "🟢 BUY BTC at 48,732.5 · stop ... · target ...", "🔴 SELL Gold ...", "🟡 WAIT · BTC: don't buy yet". A WAIT no longer
  carries "PROBABLE SELL" in its title. The Mattermost card starts with "What to do", then the levels, then the reasons. Weak
  ideas (near misses, early reversals) are marked weak. Price moves, news, events and market views say "No buy or sell
  suggested"; a bot's own trade says that there is nothing for you to do.
- **The chart's trend box in plain words:** "WAIT: big and short trend disagree", the big trend with the time it looks back
  over, the short trend, and what the newest pattern suggests ("failed, ignore it"). It said only "Probability of down trend
  95.1%", which read like the chance of a winning sell.

### Security
- **Claude can't commit or push a secret or withdrawal code.** A check (`scripts/guard.py`) runs before each of its commits and
  pushes and refuses keys, `.env` and key files, and code that calls withdrawals. Until now the secret scan ran only on GitHub,
  after the push. Nothing changes in the app.

### Fixed
- **Trades booked on a low timeframe now show properly on the higher ones.** On 7m the line from entry to exit and its profit
  were missing on most days (its candles start at midnight, the trades were placed on another grid); STRONG and idea marks
  could sit one candle off there too. On 1h, 4h and 1d several trades inside one candle printed over each other: now one mark
  says "3 trades +12.40", and entries or results on the same candle are added up.
- **P&L in the pull-down list but not on the lock screen.** Some phones keep only notifications newer than the last unlock
  there, and ours updated the old one. Each update is now a new notification that takes the old one away; "Send it now"
  sounds once, the updates stay silent. Settings > Alerts says where to look in the phone's own settings.
- **P&L on the lock screen did not show on a locked phone.** It was sent at low urgency with a 5 minute life, which an
  idle phone may hold back until it expires. It now goes at high urgency, the first one within seconds of choosing it
  (also without a position), and Settings > Alerts says when the last one was sent or why it failed, with "Send it now".
  A phone that says Web Push is on but that the server had dropped signs itself up again there. Jarvis
  (`lock_screen_pnl`) tells the last send too. Migration 0088.
- **False spikes no longer stay on the chart.** The exchange sometimes corrects a candle after it is published; the app
  copied each candle once and kept the old one. It now compares the last 3 days with Delta at every start and every hour
  and takes over what changed. A false low on 27 Dec had hidden a head and shoulders on the 7m chart, and such a candle
  also reaches the indicators and strategies.
- FRVP names no longer print over each other when two of them have nearly the same POC.
- The Patterns layer now says in the top left corner which pattern was found last, or that there is none; a click goes to it.

### Tested, not built
- Value area, FRVP, MACD, RSI, zones and SMC as extra conditions for STRONG, one by one, together, and learned by small trees:
  none made it better on 873 old trades (docs/strategies/strong_4h.md, section 6). The score stays as it is.

### Added
- **Live P&L on the phone's lock screen, second by second** (a small Android app, `android/`, 25 KB): each open symbol and its
  P&L after fees in green or red, only while a trade is open, also as a widget. It holds a key of its own that can read this
  P&L and nothing else (Settings > Alerts > Live P&L app: connect, remove). Online only while the screen is on; a number
  older than 12 seconds is taken away. Setup, with the one Cloudflare rule it needs: docs/phone-app.md. Migration 0089.
- The lock-screen notification now reads the same: 🟢 / 🔴, symbol and P&L after fees, every minute (was: before fees, every
  5 minutes). Jarvis (`lock_screen_pnl`) knows the connected phones.
- **MACD pane on the chart** (new "MACD" switch, `MC` in the full screen's rail), like TradingView's CM_Ult_MacD: line green over
  / red under its signal, four-colour histogram, a dot at each cross once the candle has closed. On by default on a
  computer, off on phones and in multi-chart panels (each keeps its own choice). Information only: on old prices trading
  its crosses lost after fees (docs/strategies/macd.md). Jarvis: `macd` (read, free answer), "show macd on the gold chart".
- **Reversal patterns on the chart** (new "Patterns" switch, every timeframe, every chart and multi-chart): double and
  triple top / bottom (M / W), head and shoulders and inverse, rising and falling wedge. Drawn with the neckline, forming
  or complete, target and where it is wrong, how it ended, and what that shape made on average before.
  Information only: on years of prices they did no better than random entries (docs/strategies/chart_patterns.md), so
  nothing alerts or trades on them. Jarvis: `chart_patterns` (read), "show reversal patterns on the gold 1 hour chart".
- **STRONG, calm month: a new paper bot** beside the STRONG one. It takes the STRONG ideas only while the last 28 days
  were quieter than usual for the past year; on old prices the rule was not made from, that did better (+0.37R against
  +0.19R a trade), promising, not proven (docs/strategies/calm_month.md). Off / Paper on Bot -> Ideas, which also says
  whether the month is calm. Its hourly history is downloaded by itself. Migration 0087.
- **STRONG signals on the chart** (new "Strong" switch, every chart and multi-chart): ⚡ arrow = STRONG, 💎 square = calm
  month, each with BUY or SELL and the entry; a circle where it ended with the result; grey WAIT = held back. The one
  running has lines for entry, stop, and where the stop starts to follow. Jarvis: `strong_signals` (read), "show strong
  signals on the bitcoin chart".
- **Alerts say what to do in plain words**: phone notices start with BUY, SELL or WAIT, then the strategy, entry, stop,
  exit and why, in place of a list of raw fields. Mattermost cards name the strategy and the call on their first line.
  A STRONG alert says when the month is calm; a calm-month idea while an earlier STRONG still runs is its own alert.

### Changed
- **STRONG needs the 1h trend as well as the 4h.** When the score is high enough but the 1h is mixed or against it, the
  alert, the chart and Jarvis say WAIT with the reason; the BUY or SELL goes out as soon as the 1h agrees. No paper bot
  trades a WAIT; each is still graded, so the rule can be checked. Tested: signals from the 1h alone, or with the 1h as
  the main trend, did worse than the 4h (docs/strategies/strong_4h.md, sections 4 and 5).

### Fixed
- Chart markers from before the first candle no longer pile up on the left edge.
- Alerts of paper trades without a target showed a made-up take-profit far away; they now say the stop follows the price.

### Added (learning)
- `bash scripts/server.sh learn`: fills the exit scoreboard and the missed ideas at once instead of over hours, then
  prints one report (prices, alerts, paper bots, scoreboard, what was learned). No AI, no orders, no settings changed.
- **Exit scoreboard** (Weekly review page): every idea of Confluence with room and the STRONG alerts, traded or not, is
  replayed with 13 ways of leaving side by side, so progress shows from the first week. Best first, in dollars and R after
  fees, against the bot's own exits, and whether it could be luck. It only measures; it changes no exit. Filled from the
  ideas already sent. Jarvis: `exit_scoreboard` (read). Migration 0085.
- **Self-improvement, behind a switch** (Weekly review page; off by default, paper only): Confluence with room and the
  STRONG alerts try one exit change at a time on new paper trades, keep it only when it clearly wins after fees, and take
  it back when it stops helping. It cannot touch live settings, sizes, risk limits, open trades or its own rules. On old
  prices it did no harm and found no lasting gain (docs/strategies/self_improvement.md). Jarvis: `self_improvement`
  (read), `pause_self_improvement` (safe), a `self_improve` card to switch it on. Migration 0084.
- **The alerts learn from their own results every night** (Bot -> Ideas, "What the alerts learned"): per alert kind and
  symbol how many were right, failed, missed a winner or avoided a loss, and R per trade after fees. A kind that loses
  on a symbol says WAIT there by itself (undo on the Jarvis screen); bringing it back is a card. Lessons from Claude's
  nightly research are tested on the alerts that come after them before they are used, and can be turned off.
  Jarvis: `alert_learning` ("what did the alerts learn"). Migration 0083.
- `bash scripts/server.sh update` ends with a health check: it waits until every part is up, or names each part that is
  not and how to see why (`server.sh check` runs it alone). It only looks; nothing is rolled back.
- **Missed ideas "with room"**: every idea is also replayed with the stop 4 times as far away, a quarter of the lots and
  a trailing exit (the rule of Confluence with room, the same dollars at risk), beside its normal result on the
  Dashboard card and Bot -> Ideas; and how many stopped ideas were 1R or more ahead first. Migration 0082; Jarvis
  `missed_ideas` tells both. Study of 6,000 ideas: docs/strategies/exits_2026-12.md.

### Changed
- **STRONG alerts moved to the 4h chart**: stop 1.5 ATR of the 4h chart and a trailing exit in place of the tight 1h
  stop and 2R target, which lost in every period tested (docs/strategies/strong_4h.md; better, not proven). One at a
  time per symbol, so far fewer alerts. The card has the exit plan and the dollars at risk. A STRONG alert whose own
  record loses is not sent, and Claude sees that record when it reviews one. New paper record: `conviction_4h`.
- Dashboard, Missed ideas: dollars are the main number everywhere on the card (R small beside them), and the best and
  worst type are picked by dollars.

### Added (what the missed ideas would have made)
- **Bot -> Ideas, "If you had taken the missed ideas"** (7, 14 or 30 days): every idea alert nobody took is replayed
  on 1-minute prices from its alert (out at the stop, at 2R or after 48 hours, fees in). By type, and with or against
  the 4h trend: how many would have hit the target or the stop, R and dollars, and a verdict from 20 finished ideas.
  Also with one trade per symbol at a time, since many overlap. Past ideas are filled in for 90 days back.
- **Recent ideas**: instead of "alert only", what each one would have made; an alert folded into a stronger one says so.
- **Dashboard, "Missed ideas"**: a small card with the total, one trade at a time, the best and worst type and the last
  three; "All ideas" opens the table (`/bot?tab=ideas`).
- Jarvis: `missed_ideas` ("what did I miss"), answered without the AI.

### Fixed
- **The phone no longer logs off early**: when it slept or lost its signal while the login was being renewed, the next try
  used the old key and the server took it for a stolen login and ended it. That try now works until the renewed login has
  been used; after that an old key ends the login as before. Still 1 hour without use locks, 12 hours at most. A "no" from
  something between the phone and the server no longer shows the login screen either, and the audit log says why a login
  ended (`auth.login_ended`). Migration 0086.
- Recent ideas: a trade that Confluence with room took on paper was shown as "alert only".
- On a chart, tapping Ask before the page had loaded its own Claude usage pill showed two of them.

### Changed (paper P&L at one fixed size)
- **Leaderboard: a Symbol column** (what each strategy traded, LONG / SHORT when a trade is open, and each symbol's
  own P&L when there are several).
- **Every paper trade is shown at the same size: BTC 1,000 lots, gold 10,000 lots** (other symbols: one whole coin), so
  dollars compare from trade to trade. Gold was at most 1,000 lots before. Old trades are shown the same way. Bot
  page, Journal, ideas, reviews, reports, alerts and Jarvis all use it (view `bot_trades_shown`, migration 0080).
- R, win rate, the guards, the tuner and the live-readiness checks are unchanged: they still read the trade as it was
  simulated. Live trades keep their real size and real money.

### Fixed (Ask shown twice)
- On a page without a chart, the Ask button opened a menu with a second Ask and a second Claude usage pill over the
  LIVE bar. One tap now opens the Ask window, another closes it. On a chart the menu has Explain and "Ask about this
  chart"; the usage shows there only when the page doesn't show it already. Narrower computers have it in the Mindset row.

### Fixed (bot card amounts)
- Dashboard, Trading bots: a long amount ("−$2,789.97") broke after its minus and ran out of its box. Each box is
  now as wide as its amount.

### Fixed (lots for $1)
- **Risk page, "What a point is worth"** said "Lots for $1 / point" without saying which move. It now shows both:
  the price moving $1.00 (gold: 1,000 lots) and its smallest move (gold $0.01: 100,000 lots, over Delta's limit).
- **"How many lots?"** under it: your $ and your price move give the lots; "Test this size" prices it like a real
  order (value, margin at your leverage, fee, risk rules) and sends nothing to Delta.
- With a position open, the figure is checked against the profit Delta itself reports, with a warning if they differ.
- Jarvis: `lot_value` ("how many lots for $1"), answered without the AI.

### Added (where each bot is)
- **Bot -> Overview, "Where each bot is"**: a ring per bot with its place in the loop (Trade, Check, Improve,
  Prove), read from the records. Under it: its paper result, last night's test, how many settings changed, and how
  far the new setting's proof is.
- **"Show what was done"** on each bot: a year of settings changes in one list (the nightly tuner, saved by you or
  through an approved card, on / off, Jarvis's pauses), each paper change with the results before and since and
  whether it helped (only after 10 trades on both sides), with Undo.
- A bot that is switched off says so in a warning: it makes no paper trades and is not tested, so nothing improves.
- Confluence with room has no settings form, so the nightly tuner skips it; the screen now says so.
- Jarvis: `bot_journey` ("which phase are the bots in", "are my bots improving"), answered without the AI.

### Changed (the chart's order bar) and fixed (screens that hid a failure)
- **The order bar over the full-screen chart is one slim row** (about half as tall): size, stop / target, odds and
  wide LONG / SHORT buttons on one line, with the daily loss limit, nearest levels and ideas as tiles at the right
  that open on a click anywhere. With a position open the tiles go on a thin line under it. It wraps on a
  narrower window instead of hiding things behind a sideways scroll. Phones keep their sheet.
- **A list that fails to load no longer says "none".** "No open positions" (dashboard, Positions, phone Trade, the
  chart's order bar), open orders, a missing stop-loss, history and alerts now say they couldn't load, with
  "Try again"; a failed refresh says the rows are the last answer.
- **One line on every screen when the live feed is in trouble** (`src/trouble.ts`), the full-screen chart and
  multi-chart included: not connected (after 5 s), no new price for a minute, or Execution, Risk or the account
  check not running. Nothing shows while all is well. Jarvis already sees the same agents with its health tool.

### Changed (easier to read and press)
- **LONG, SHORT and every selected button are readable in all 14 themes.** Most themes had white words on a
  bright colour (1.3:1 on lime); now each theme has its own text colour for green, red, amber and accent
  buttons (`--on-pos`, `--on-neg`, `--on-warn`, `--on-accent`), at least 4.5:1. The chart's tool buttons and
  Jarvis's tabs too. `contrast.test.ts` checks the colours and `e2e/readable.spec.ts` measures real screens.
- **Bigger tap areas**: the whole row of a tick box works (44 px on a phone), and links like "All →" are taller.
- **Dashboard**: open positions moved up beside equity, the calendar and critical news share one column, and the
  leaderboard's filters sit on one line under its title.
- **A dark backing behind the price** on the phone's Trade page in the space themes; the sky stays around it.
- **The Ask window grows out of the button you pressed** (a quarter of a second; not when the device asks for
  less motion).
- **A narrow phone** keeps KILL SWITCH on the top line in every theme.
- Ideas from Impeccable's rules for working apps (Apache-2.0); nothing from it is installed.

### Fixed (logged out too early)
- **Open tabs no longer log each other out.** When one tab renewed the login, the others' live connection was
  dropped within 30 seconds and they went to the login page; two tabs renewing at the same moment looked like
  a stolen login and ended it everywhere. Tabs now renew one at a time and pick up each other's renewal.
- **A dropped connection is not a logout.** After a laptop wakes up, a wifi drop or a deploy, the app
  says it can't reach the server and carries on by itself. The login page comes only when the server says the login is over.
- **KILL SWITCH stays on the top line** whatever the computer's font or the text size: the pickers and
  the day's P&L shrink instead.

### Changed (stays logged in for an hour)
- The app now locks after **1 hour** without a click or key, not 15 minutes, and then asks for your login.
  Using any open tab keeps the others unlocked too. After 12 hours you log in again, as before. On a server
  set up earlier, check that `.env` has `API_SESSION_IDLE_MIN=60`.

### Fixed (Ask answers with Claude)
- **The Ask window now goes to Claude.** "Buy or sell now?" was caught by a free rule that answered with a
  status text about Claude's signals, and the window put a green BUY badge on it. That was not a call.
  Every question typed there now goes to Claude, which reads the chart first; only a short plain fact ("price?",
  "what time is it") still comes from the app at once.
- Each answer says who wrote it: **Claude** or **app data, no AI**. If Claude is off, the plan is used up or
  it takes too long, you get the app's own chart reading, and it says why.
- The BUY / SELL / WAIT badge shows only for a real call, not when a text just names the choices.
- On a computer the button is now **💬 Ask** in the top bar beside the time, and Explain / Ask drop down from
  it; phones keep the corner button.
  The windows are solid now, so prices behind them don't show through.

### Fixed (the phone's full-screen chart)
- **The top row is no longer cut**: the chart was taller than the screen, so a small swipe pushed the top row
  under the phone's status bar and hid the times at the bottom. It now fits the screen exactly and stays
  clear of the camera notch and the home bar. A wide phone font can't push KILL SWITCH off the edge either.
- **Explain and Ask no longer cover the RSI**: they and the AI usage pop out of one small 💬 button in the
  bottom right corner, and tuck away when you pick one or tap elsewhere.
- **The same button is on every page** (not on Jarvis's own page). On a page without a chart, Ask takes any
  question, or does screen commands at once ("open gold 1 hour chart").

### Added (text size)
- **Make all text bigger**: Normal, Large, Larger or Largest. Pick it in the top bar beside the theme, on the
  phone under More, in Settings -> Account, or with **Aa** on the full-screen chart's left rail. It covers
  every screen, the chart's prices and times, and the names on zones and lines.
- Kept on each device, so the phone and the desktop can differ. Open charts in other tabs follow at once.
- Jarvis does it by voice or typing, without AI: "bigger text", "smaller text", "normal text" (Hindi and
  Kannada too).
- On a phone the top bar and the chart's floating buttons keep their size, so KILL SWITCH is never cut off.

### Removed (the stopped bots)
- **The 14 stopped bots are gone from the app**: the autopilot, the pullback bot, MTF trend, OB zones 1:4,
  Confluence 2R and STRONG, Club, the four missed-idea bots, FRVP POC and smart money 15m / 1h. They lost or
  did not hold in the long tests. Left: Confluence with room, OB zones (trailing), OB bands, Claude's ideas,
  Jarvis's own book and the STRONG alerts' record.
- **Nothing you use is lost**: every trade stays in the Journal and Analysis, every alert, chart layer and
  setup card still comes. A trade of a removed bot that is still open keeps its stop and target and runs to
  its exit.
- Bot page: no Autopilot tab and no pullback switch; Ideas has a switch only for the two bots that trade
  ideas; **Risk per paper trade** and the setup cards' settings are at the end of the Strategies tab.
- Mattermost `/bot`: status, risk, report, week. `off`, `paper`, `live` and `trades` say the bot was removed.
- Jarvis: `bots` shows each bot (on / off, R today, 7 and 30 days); its autopilot tools and cards are gone.
  An old open card or undo for them says so instead of failing.
- Fixed: Escape closes a window (kill switch too) from the first moment it shows.
- Deploying removes the old `autopilot` container by itself (migration 0079 cleans the settings).

### Changed (a simpler app)
- **A shorter menu on the desktop**: Strategies, Audit, Server and Commands sit behind **More**, like on the
  phone. Multi-chart is with the daily pages. Nothing is gone; links and voice commands open them as before.
- **Stopped bots are folded away on the Strategies page too** ("Show stopped bots" brings them back), and the
  stopped Pullback bot's settings on Bot -> Overview are one closed line.
- Removed: the old `/ui` login page (the address opens the app), the finished order-flow research script
  (`server.sh research`; its findings stay in docs/archive) and the Phase 1 check (`local.sh smoke`), and code
  nothing used.

### Changed (smooth screens on desktop and phone)
- **Scrolling is smooth in the HUD and Aurora themes**: the blur behind every card is gone (cards are a
  little more solid instead). Bot, Risk, Strategies and Dashboard took 30 to 48 ms a frame, now 17.
- **Screens appear whole** instead of jumping while their cards fill (at most 0.4 s; the trading screens
  never wait). Reports, news and charts seen in the last 3 minutes show at once and refresh; positions,
  orders, prices and limits are always read fresh.
- **Chart names no longer print over each other** (zones, trend lines, BOS / CHoCH / BUY / SELL); a name
  without room is left out, its line or mark stays. Short axis names in multi-chart panels.
- The selected tab is highlighted in HUD themes; the phone's bottom menu is solid; the dashboard's bot
  leaderboard has room for its table. The app's libraries are a file of their own, kept after a deploy.

### Fixed (pop-ups in HUD and Aurora themes)
- **Multi-chart: symbol and timeframe can be picked on every chart.** In themes with blurred cards the
  lists opened far from their button, often off the screen. Lists, tooltips, pop-up windows and the order
  sheet are now drawn on the page itself, above the full-screen chart.
- Each multi-chart panel remembers its timeframe after a reload or a symbol change.

### Changed (few bots, tested well)
- **Only three bots keep trading on paper: Confluence with room, OB zones (trailing) and OB bands**, plus
  Claude's ideas, Jarvis's own book and the STRONG alerts' record. The other paper bots (autopilot, the
  pullback bot, MTF trend, OB zones 1:4, Confluence 2R and STRONG, Club, missed ideas, FRVP, smart money)
  stop opening trades and are folded away. Open trades keep their stops, history and alerts stay, each can
  be switched on again. A bot running LIVE is not touched: switch it off yourself.
- The quality book is now "Bots under test".

### Added (worst-drop check and shadow account)
- **Worst-drop check** on each bot under test: how deep a drop is normal, and "worse than bad luck: pause
  it" when its paper record is outside 95 % of 2,000 random runs of its old trades.
- **Shadow account** (History -> Report card): all your own trades run again under five fixed rules, in
  dollars after fees, beside what you got. Jarvis: "show my shadow account".

### Added (Confluence with room)
- **Every bot was tuned on 2020 to 2023 and tested on 2025 to 2026** (3,840 settings). Most still do not
  work. A four times wider stop helped nearly everywhere, and Confluence with it earned in both periods
  (+0.22R, then +0.24R a trade after costs; not proven yet). It now paper-trades as its own strategy,
  "Confluence with room": same dollars at risk, smaller size, no target, a trailing stop. No live
  setting changed. docs/strategies/tuning_2020_2026.md

### Added (your bots on 2020 to 2023)
- **Bot -> Overview shows how every bot did on four years nobody tuned it on**, with a Pause button for
  the ones that lost in every year and still trade: the autopilot, Confluence, trend reversal, false
  break and smart money 1h (FRVP, retests and smart money 15m did too; they are off by default). Only OB zones (trailing) and OB bands earned something, not proven. The quality
  book's two members made nothing. Nothing is paused by itself. Jarvis: "which bots are losing".

### Added (idea desk: funding, open interest, a stricter test)
- **Claude's ideas can use funding and open interest** (who is crowded, is new money behind a move).
  Two years of it are downloaded from Delta by itself. 12 new ideas come with it; 1 passed and goes on
  paper: a BTC 1h breakout with the trend while open interest rises. A hint, not proof
  (docs/strategies/idea_desk.md).
- **"Proven" is harder to reach.** Besides 30+ paper trades that earn after fees, an idea must now be
  95% sure not to be luck, and that bar rises with every idea tried. The screen and Jarvis show the
  percentage, and the paper result of all ideas together.
- **A second exam on 2020 to 2023.** A BTC idea on price alone must also have earned in those years,
  which no idea was written on. The app downloads them once (8 MB). The first two ideas passed it:
  about +0.3R a trade over 148 and 176 trades, with a losing 2022. Ideas already on paper take the
  test at the next session and are stopped if they fail.
- **Funding is charged** in the tests and on the paper record (BTC every 8 hours, gold every 4).
- Fixed: Claude's pattern table always showed 0.00 for conditions without a side (volume, squeeze); it
  now follows the way the price was going.

### Added (Claude's idea desk)
- **Claude now invents strategies itself** (Bot -> **Claude's ideas**). Every night at 02:30 IST it
  reads the BTC and gold charts, writes up to 12 new strategies, and code tests each one on past
  prices after fees. The ones that hold are paper traded, up to 8 at a time. "Find new ideas now"
  runs it on request (at most every 2 hours). Paper only: nothing here can touch real money.
- **Paper decides.** A losing idea is stopped by itself (from 12 trades), the next one takes its
  place, and only 30 paper trades that earn after fees count as proven. You get an alert each time.
  The paper trading runs without Claude too.
- It starts with 42 ideas already written and tested; 2 passed (docs/strategies/idea_desk.md).
  Missing price history is downloaded by itself the first time.
- Jarvis: `idea_desk` ("show me Claude's ideas"), `ask_idea_desk` ("find new strategies"), and
  `test_strategy_idea`: tell it your own idea and it tests it. Migration 0076.

### Added (Jarvis's build list of 19-25 Dec, ideas 8 to 29)
- **A cap on what one position can lose** (ideas 12 and 25). Risk page -> Order size: "Most one
  position may lose at its stop", 1% of your account. It counts the whole position: what is open,
  what is resting and what you add. The default is **warn**: a red alert when an open position is
  past it, also one you opened by hand on Delta, with the number of contracts that would fit.
  **Block** also refuses the order in this app. Nothing is ever closed for you, and orders placed
  on Delta's own site cannot be refused, only warned about.
- **Where the bots enter** (ideas 13, 16, 19, 24, 26, 28): Bot -> Overview shows whether trades
  against the 4h trend, far from a 30m zone, without room or with a tight stop do worse than the
  others. All strategies together, old trades included. It only measures. Jarvis: `entry_tags`.
- **Backtests load Bybit history by themselves** (ideas 8 and 10) and say how long it takes. A run
  with nothing to test now fails with the reason instead of saying "done".
- **The pullback bot can be paused by Jarvis** (idea 21), with undo, and by the edge guard. It also
  respects a hold on the pullback setup, like the autopilot.

### Fixed
- **"Target = entry"** (ideas 11, 14, 15, 18, 23). MTF trend, OB bands and OB zones have no fixed
  target; the app stored their entry price as one. The trades were not broken: their stop follows
  the price, and a stop at the entry means break-even. So they are not voided. They now say "no
  fixed target", and an open trade whose stop moved shows its real R instead of 0. A trade with a
  target or stop on the wrong side is refused.
- The score of blocked signals for those strategies used the same wrong target; it is redone.
- **Trade counts in Jarvis** (idea 9): `trades` added up only the newest 25. Totals now cover the
  whole period. No history was lost.
- **"Autopilot size does not match the plan"** (ideas 22 and 29) was never a sizing fault. The
  plan's `risk_pct` is the stop distance as a % of the price, and the AI reviewer read it as % of
  the account. The reviewer now gets it labelled correctly.

### Tested and left out (docs/strategies/entry_filters.md)
- Stop to break-even at +1R and locking +2R at +3R on every strategy (ideas 20, 23, 27): over the
  last 180 days they cut MTF trend from +0.57R to +0.32R and +0.09R a trade.
- Trend and location filters (ideas 13, 16, 17, 19, 20, 24): on older prices none made a real
  difference (at most 0.04R a trade better on the chart strategies), and no alert idea became
  profitable in both periods. Several got worse.
- Migration 0075.

### Added (did it also work on older prices?)
- Every strategy card says how its LIVE settings did on up to two years of older prices, next to
  the last 180 days: held, lost, lost lately, too few trades, or not checked yet.
- The weekly summary starts with a red warning when a strategy that trades real money lost on
  older prices. Nothing is paused for you.
- Claude's "strategy of the week" (the 10-minute signals) prefers strategies that did not lose there.
- Jarvis: ask "which strategies lost on older prices" (`strategy_tuneup`, free answer).
- Filled in every Sunday, or now with `bash scripts/server.sh strategy-tuneup`. Needs
  `server.sh history 770` once.

### Changed (settings must also hold on older prices)
- The nightly paper tuner takes a new setting only when it also beats the current one on older
  prices, up to two years back, that its search never saw. Before, the last 180 days decided alone.
- The same check now stands before every card that suggests a LIVE setting (the Sunday tune-up and
  copy to live).
- The Weekly review page and Jarvis (`paper_changes`) say why a setting was refused.
- It needs older candles: with fewer than 100 days before the window nothing is changed, and the
  note gives the command (`bash scripts/server.sh history 770`).
- Tested on the past (docs/strategies/quality_book.md): fewer changes, but tuning itself has not
  been shown to add profit.

### Added (quality book: few trades, only what held up)
- Bot -> Overview has a **Quality book (paper)** card: the paper strategies that made money on
  prices they were not tuned on, MTF trend and Club, with one position per symbol at a time.
  It shows the result in R after fees, trades a week, and whether each strategy is running.
- Expect 2 to 3 trades a week, not 1 to 2 a day. The two-year test
  (docs/strategies/quality_book.md) showed that adding OB bands and OB zones loses money before
  the months their settings were tuned on.
- The morning card says what the book did yesterday and, when it did nothing, why.
- STRONG alerts are now opened as paper trades with their own record (Bot -> Ideas). Before, they
  were only graded, although this changelog called them paper trades. They are not in the
  quality book: replayed over two years without Claude they lost a little after fees.
- Smart money 15m, FRVP and the missed retests stop paper trading (clear losers after fees). Their
  alerts stay, and you can turn each back on in Bot -> Ideas. Autopilot was left alone: it already
  skips a setup by itself when the nightly replay loses.
- Jarvis: ask "how is the quality book" (`quality_book`, free answer). Migration 0074.

### Added (paper and live settings side by side; copy to live)
- Strategies -> Settings has two tabs, **Paper settings** and **Live settings**, and lists what
  differs between them. Each tab saves only its own set. Until now the page edited the live
  settings even for a strategy in the paper state, whose paper trades do not read them. On the
  live server, saving paper settings needs no code.
- **Copy to live**: when paper settings prove themselves you get a card (Weekly review page and
  Jarvis) to copy them to live. Proven means at least 10 paper trades since they last changed,
  with a positive average R after fees, and a 180-day backtest that beats your live settings.
  Nothing is copied until you approve. Your risk %, contract cap and symbol are never part of it.
  A rejected card does not come back for 30 days.
- The Weekly review page and Jarvis ("paper changes") show how far each paper setting is.
- Migration 0073.

### Added (Claude checks STRONG alerts before they reach your phone)
- Each STRONG conviction alert gets one short look from Claude first. "Send": it goes out with
  Claude's reason on the card. "Hold": it does not go to the phone or the channel; the idea stays
  a paper trade, is graded like the others, and the reason is stored.
- Nothing is blocked silently: when Claude is off, fails or takes over 90 seconds, the alert is
  sent, labelled "not reviewed by Claude". MEDIUM ideas are never reviewed.
- Jarvis's `conviction_board` shows each review and how the held ideas did. Migration 0072.
- Fixed: a conviction idea at the same rounded price as an old one was not recorded, so its
  alert could repeat every 10 minutes.

### Added (morning verdict card)
- Every morning at 06:00 IST one message in Mattermost: yesterday's duels (who won each, in R
  before fees), the last 30 days' totals for the app and for you, who is ahead and why, and at
  most one thing that waits for your decision (a live suggestion, a missing Claude model, or last
  night's paper change). It only reports. No AI needed. If the server was down until after noon
  IST, that day's card is skipped.
- Jarvis: ask "morning", "daily verdict" or "how did yesterday go" (free answer,
  `morning_verdict`), also सुबह / ಬೆಳಿಗ್ಗೆ.

### Changed (model fallback goes down only, alerted)
- When a Claude model is gone, the fallback moves only to a smaller model (Opus, then Sonnet,
  then Haiku), never up, so it never costs more than planned. Each switch is announced to the
  owner once (model.switch alert, from the reviewer loop), not only in the weekly check.

### Added (Claude models: the app copes when one is gone)
- If a Claude model is retired, renamed or not on your plan, the same request goes to the next one:
  Opus 5.5, then Sonnet 5.5, then Haiku 5.5 (the last one tries upwards: Sonnet, then Opus). This
  covers reviews, the analyst, the market journal, Jarvis, screen commands and translations, on the
  Claude plan and on the API key. Only for "this model is not available": a rate limit or any other
  error behaves as before. Each switch is logged and stored (at most one row a day per task).
- Your model settings are never changed: each new request tries your model first.
- Every Sunday at 01:00 IST a check says which models you use are gone or being retired, and which
  newer ones exist: one alert, and a "Claude models" card on the Weekly review page. Looking up the
  list needs ANTHROPIC_API_KEY (free call); on the Claude plan alone the check reports only the
  models that failed as gone in the last 7 days, and says so.
- Jarvis: ask "model status" or "which model" (free answer, `model_status`). Migration 0070.
- Screen commands and translations now also work on Opus or Sonnet (they refused the request).

### Added (paper settings apart, the challenge)
- Paper and live settings are separate: strategies.paper_params (migration 0067). A strategy in
  the paper state trades with paper_params; live is unchanged.
- The challenge: your closed trades against the app's graded calls on the same symbol and side,
  in R before Delta's fees (engine/analysis/challenge.py). Each closed trade of yours gets one
  duel alert (challenge.duel) saying who won; Jarvis reads it with challenge_board.

### Added (Weekly review page)
- Weekly review (left menu, or say "open the weekly review"): the paper settings the app changed
  in the last 7, 30 or 90 days, each with its numbers and an Undo, what the last nightly test
  said, and the suggestions for your live settings. A suggestion changes nothing until you tap
  Approve; it is then saved through the Strategies route, with your code when the strategy trades.
- The weekly tune-up message says how many paper settings changed and points to this page.
- Jarvis's `paper_changes` also lists the live suggestions waiting for you.

### Added (paper tuner: paper settings improve themselves)
- Every night at 02:00 IST each strategy in the paper state is re-tested on the last 180 days, one
  setting at a time, and the winner is saved to its PAPER settings: only when it is better after
  fees in both halves of the window, on 30+ trades, without a much deeper drawdown. At most one
  change per strategy per day. The live settings are never touched.
- Every change is logged with before, after and the numbers, and can be undone; an undone change
  is not made again for 30 days. Jarvis: `paper_changes` (free answer: "paper changes") and
  `paper_undo`. Migration 0069.

### Added (challenge scoreboard)
- History -> Challenge: the app's R against yours for the last 7, 30 or 90 days (before Delta's
  fees), who leads (named once both sides have 10 graded trades), and every duel with one line on
  why it went that way. "Only the ones I lost" shows just your losses. API: GET /stats/challenge.
- Fixed: Jarvis's challenge_board counted none of your trades (it looked for fields the report
  card does not have), so your side always read 0. It now shows the same numbers as the screen,
  for the last 30 days, with the latest duels.
- Fixed: the app's WAIT calls are no longer scored as its trades, nor paired in a duel.

### Changed (alerts and Jarvis without the subscription)
- The conviction score (STRONG alerts, paper trades) runs with or without the Claude subscription;
  before, the whole reviewer loop was off without AI.
- Jarvis's free brain answers the signal records without AI: conviction board, Claude's signals
  and the strategy of the week, nightly research, weekly tune-up.
- Still AI-only, so they pause without the subscription: Claude's own 10-minute signals and the
  nightly research session.

### Changed (AI on the subscription only)
- When the Claude subscription is on (CLAUDE_CODE_OAUTH_TOKEN), a failed call is now an error,
  not a silent retry on the API key. The retry is opt-in: AI_CLI_FALLBACK_API=true.

### Added (conviction score: paper trades, strong alerts for manual trading)
- Every 10 minutes, both sides of BTCUSD and XAUTUSD get a score out of 7 from what the chart
  already shows: 4h trend (+2, required), 1h (+1), 15m (+1), price at the key level (+1), Claude's
  signal agreeing (+1), funding not crowded against the side (+1). STRONG (5+) goes to the phone;
  MEDIUM (4) is only paper-traded and graded. There is no daily trade limit: quality comes from
  the score, and the record shows whether it makes money over time (Jarvis `conviction_board`).
- Market sentiment in plain words on every card: trends agree or mixed, crowded funding, RSI
  extremes, how many major headlines. A fear & greed index is not included: that site is not in
  this session's network allowlist.

### Added (Claude's BUY / SELL signals every 10 minutes, BTCUSD and gold)
- The market journal now asks Claude every 10 minutes (was 15) per symbol, and with the usual
  questions it applies ONE strategy, the strategy of the week: the one whose latest weekly
  tune-up is best in both halves (OB zones 3m until the tune-up has results). When that
  strategy's rules are met it says BUY or SELL with entry and stop; the card goes to Mattermost
  (🧠, the timeframe table, 2R / 4R targets, a warning when the timeframe rules would wait),
  once per idea per hour, and is graded passed / failed like every alert. Mostly NO TRADE, which
  stays quiet. A doubted kind is recorded and graded but does not ping the phone.
- Usage: ~288 check-ins a day (cap 300). Every 30 minutes instead while the plan's 5-hour window
  is over 70 % or a weekly one over 85 %. Jarvis: `claude_signals` (read); doubt_alert_kind
  works on `signal.claude`. Signals only: nothing places orders.

### Added (nightly research on spare Claude usage)
- Every night from 01:30 IST, while the Claude plan has room (5-hour window under 50 %, weekly
  under 70 %), Claude reads the graded alerts and closed trades and suggests ideas (e.g. "skip
  reversal alerts in Asian hours"). Code tests each one on our own records, older and newer half
  separately; only ideas better in both "hold". Two rounds a night: the second sharpens what was
  close. Results go to Mattermost, the morning plan and Jarvis (`research_notes`). Nothing
  changes or trades on its own. Migration 0066.

### Changed (full-screen chart)
- The indicators & settings column (ƒx) closes itself once used: a plain click on the chart
  hides it (not while drawing or picking a drawing); ƒx opens it again.

### Changed (Claude usage on every page)
- The Claude plan pill ("Claude 5h 6%") now sits in every page's top bar on tablets and
  computers, not only on the full-screen chart. On phones the top line has no room next to
  KILL SWITCH, so there it leads the Mindset row (it stays when the tips are hidden).

### Changed (faster CI)
- CI runs its slow parts side by side: the Python tests in two halves, the browser tests
  in two (desktop, phones), so a normal run takes about 4 minutes instead of 7.
- Every CI job has a time limit, so a stuck run fails in minutes instead of hanging for hours.
- The browser tests no longer install system fonts on every run. On 2026-12-23 that took
  13 minutes on a slow mirror; the runner already has what Chromium needs, and the libraries
  are installed only if the browser does not start.

### Added (the strategies learn every week; you decide)
- A weekly tune-up (Sunday 00:30 IST): every strategy is re-tested on the last 180 days, one
  setting at a time (trail, break-even, target, value-area filter, strong close). A change is
  suggested only when it is better after fees in both halves of the period, on 30+ trades,
  without a deeper drawdown. It comes as a Jarvis card with the before / after numbers. Nothing
  changes until you approve (with your code when the strategy trades).
- Alert kinds learn from their grades: a kind whose BUY / SELL calls rarely reach 2R (under
  30 % of 20+ calls) switches to WAIT on its own (undo on the Jarvis screen); when its ideas
  start working again, Jarvis proposes trusting it.
- A weekly summary in Mattermost; Jarvis tools `strategy_tuneup` and `doubt_alert_kind`;
  `bash scripts/server.sh strategy-tuneup` runs it now.

### Added (clear calls on alerts, rated afterwards)
- Every Mattermost signal alert opens with a clear 🟢 **BUY** / 🔴 **SELL** / ⏸️ **WAIT** call,
  checked against the 15m, 1h, 4h and 1d trend, with a table (trend, RSI, price vs EMAs) and
  ★ confidence. The card's colour follows the call. WAIT means the idea runs into a bigger
  trend, too few timeframes agree, or the RSI is stretched.
- No more same-intent duplicates: signals on one candle that say the same thing go out as one
  alert ("Also seen" lists the rest), and the same call is not resent within the hour (same
  symbol, side and price within 0.3 %).
- Signal alerts now watch every symbol equally (BTCUSD, ETHUSD, XAUTUSD by default;
  `SIGNAL_SYMBOLS` narrows them). The bot still trades only `TRADE_SYMBOLS`.
- Each call is graded on the candles (2R target vs stop, within 48 h). A follow-up alert says
  ✅ PASSED / ❌ FAILED / ⌛ NO RESULT and why. Each alert shows the track record of its kind.
  Jarvis reads it with the new `call_scorecard` tool.
- The top bar's "$ of $" pill shows Claude plan usage instead when the plan is on
  ("Claude 5h 23%", with reset times and today's calls in the tooltip); Jarvis's health
  tool reports it too.

### Changed (the app's AI can run on your Claude plan)
- With `CLAUDE_CODE_OAUTH_TOKEN` in the server's .env (from `claude setup-token` on the Mac),
  the trade reviews, the analyst (/ask, Ask the analyst), the market journal, screen commands
  and translations run through Claude Code (`claude -p`, JSON output, structured answers with
  `--json-schema`) on your Pro/Max plan instead of the API key. No per-use bill: these calls
  count as $0 in the AI spend; the plan's own usage limits apply. Each call runs with no tools
  and only the token in its environment. With the API key set too, a failed call falls back to
  the API. `AI_BACKEND=api` goes back to the key. Claude Code is now in the server image.
- Jarvis runs on the plan too: each thought is one `claude -p` run whose only tools are
  Jarvis's own (served to it as an MCP server, same safety table, never an order). Steps,
  your notes while it works, "answer now", the round and time limits and cancel all still work.
  Jarvis's health check says which AI is in use.
- Settings -> Claude plan connects your plan from the app, a phone is enough (no SSH): tap
  Connect (passkey/TOTP check), open the sign-in link it shows, sign in, paste the code back.
  The server runs Claude Code's sign-in, keeps the token in its .env (never shown in the app),
  and restarts the AI services. The tab and Jarvis's health check show when it was connected
  and when to connect again (a year).
- `bash scripts/server.sh claude-token` does the same over SSH.
- Claude plan: the server now reads the token when Claude Code's screen wraps it onto two lines
  (the first tries ended "No token came back"); it never saves a cut-off token, a failure says
  what Claude Code printed (token hidden), and the tab no longer warns "deployer not reporting"
  while the deployer is busy running the sign-in.
- Deploys and roll backs no longer fail with "api is unhealthy" after a Claude sign-in try: the
  sign-in ran in a one-off copy of the API container that stayed running when a try failed, and
  that copy (with the API's health check but nothing serving) counted as the API. The deployer
  now removes each sign-in container when it ends, clears leftover ones, and the health check
  skips `compose run` copies.
- Settings -> Claude plan: once the plan is on, an old failed try is no longer shown in red;
  `server.sh claude-token` records the connection too, so the tab and Jarvis show the date
  and when to connect again.

### Fixed (the trade journal saw no stop on live trades)
- The AI review of a live trade was never told about its stop-loss or take-profit, so every
  live trade read as "no stop" (and was graded down for it), even with a bracket stop working
  on Delta. It now gets the stop-loss / take-profit orders on Delta that guarded the trade
  (an entry's bracket, the guard's position bracket, or a stop set by hand), the stop, target
  and risk from them, and says plainly when there was none. Reviews already written stay as
  they were.

### Added (today's PnL on the phone chart when flat)
- With no position open, the full-screen chart's top line shows today's realized PnL under the
  price ("today +$12,117", whole dollars from $1,000) instead of nothing. On phones the small
  symbol name makes room for the PnL line, so KILL SWITCH stays on screen.

### Added (live PnL on the full-screen chart on phones)
- With a position open, the full-screen chart shows its live PnL under the price in the top
  line ("+$38.20", green in profit, red in loss, at the live mark, before fees), on every
  screen without the order card (phones, and wide screens with the controls hidden). Hold or
  hover it for the side, size and entry. Wide screens keep Realized / Open / Total.

### Added (timeframe box on the full-screen chart)
- The full-screen chart has a timeframe box (1m, 5m, 7m, 1h, ...) in its top line, next to ←,
  while the controls are hidden (how phones open it), so the timeframe changes without
  opening ☰. On a phone it takes the logo's place, so KILL SWITCH stays on screen. With the
  controls showing, the box is among them as before.

### Added (the dip FRVP stays a day after it breaks, faded)
- An automatic FRVP whose swing price has just run through (a dip broken by a new low, a top
  by a new high) no longer vanishes at once: it stays for 24 hours, drawn faded and named
  "FRVP N (broken)", with its POC and yellow gaps (and in the trading panel's levels), while
  price is within 1.5 % of it; at most the 2 newest. Old support often turns into resistance on
  the way back, and that is where these levels sit.

### Added (a clear call in the What's happening popup)
- 💡 Explain now opens with **BUY, SELL or WAIT** and where to get in, the stop and the
  target, from who is in control and the nearest walls (the day's range when there are none):
  WAIT when price sits on a wall or is stretched (with the bounce to sell / pullback to buy and
  the break that would change it); stops go 0.1 % beyond the wall. The walls line now says
  what each is for: buy near a buy wall (stop under it), sell near a sell wall (stop above it).
  Jarvis `chart_story` gives the same call. Free, rules only; a reading, never an order.

### Added (today's AI spend on the chart)
- The Jarvis budget pill ("$1.27 of $3": today's AI spend of the daily budget, Jarvis and the
  chart chat) is on the chart: in the top line on very wide screens, otherwise next to the
  💡 Explain / 💬 Ask buttons (bottom left on phones). Tap it for the Jarvis screen; it turns red
  at 90 %. New light `GET /jarvis/budget` (polled every 30 s); "how much have you spent today"
  still answers it for free.

### Fixed (big orders: how long a wall has stood)
- Every wall showed "· 0m": walls are pooled in buckets 0.05 % of the price wide, so the
  bucket edges move a little with the price and each 30 s sighting looked like a new wall. A
  sighting within one bucket of a wall on the same side is now that wall again, so its age
  (and Jarvis's "standing N min") is right, also for walls already recorded.

### Added (what's happening on the chart, in plain words, free)
- New **💡 Explain** button on the chart (next to 💬 Ask): a popup that says what is happening
  in plain words: the trend on 15m / 1h / 4h / 1d, whether the 1h RSI is stretched, the smart
  money structure on the chart's timeframe and its latest signal, big buys vs big sells of the
  last hour, the nearest buy and sell walls, the day's range, and a **bottom line** (who is in
  control, what fits, where the view is wrong, and a warning when big players push against the
  trend). It refreshes every 30 s while open. Fixed rules, no AI: it costs nothing.
  "Ask Jarvis for more (uses AI)" hands over to the chart chat for a deeper read.
- Jarvis read tool `chart_story` (the same summary); "what's happening", "what's going on with
  gold", "read the chart" (and क्या हो रहा है / ಏನಾಗುತ್ತಿದೆ) are now answered free from it.
  `GET /market/story`. Ideas only: nothing is placed.

### Fixed (boxes in a row now share one height)
- A scan of every screen (wide and phone, five themes) found controls side by side at different
  heights; all fixed:
  - the full-screen chart's top line (▴ Hide, ← Trade, the clock, KILL SWITCH) and the app's
    top bar (clock, theme picker, KILL SWITCH): one 34 px height;
  - small link-buttons (← Trade, ⤢ Full screen…) now match small buttons (they kept the big
    size); on the chart's control row they match the pickers;
  - Strategies: each strategy's state picker matches its Settings / Pause buttons;
  - phones: text boxes match the buttons next to them (Jarvis Steer, Risk Add, Audit Refresh);
    Soft and Compact themes included; Journal: a trade's "Ask about this…" box and its Ask button.
- New browser test (web/e2e/layout.spec.ts) scans every screen for uneven control rows: same
  height and same line (a box 2 px lower fails, as the ← next to ☰ on the phone's full-screen
  chart did), on a wide screen, a phone and a phone in the light theme.

### Added (where the big buyers and sellers are)
- New chart layer **Big orders** (rail "BG", in Show, or say "show big orders / whales on the
  BTC chart", also in Hindi and Kannada), the two views pro tools use (liquidity heatmaps such
  as Bookmap / CoinGlass, and "big trades" bubbles):
  - **Walls** (solid lines): big resting limit orders in the order book now, within 1.5 % of
    the price: green buy walls (support) below, red sell walls (resistance) above, named with
    their $ size and how long they have stood. The market data agent finds them in its full
    local order book every 30 s (levels pooled in 0.05 % buckets; a wall is at least 4x the
    side's usual bucket) and stores them (`book_walls`, migration 0062, kept 30 days). Walls
    are intent: they can be pulled.
  - **Big trades** (bubbles): market orders that filled, grouped per second and side (one
    order sweeping several levels is one trade), at least 10x the usual size (and the top 1 %
    once there are enough trades); green under the bar = big buy, red over it = big sell,
    bigger bubble = bigger trade, the biggest six labelled with their $ size.
- API `GET /market/bigflow?symbol=&hours=`; engine/analysis/bigflow.py.
- Jarvis read tool `big_players` (walls now, walls pulled recently, big trades buys vs sells,
  and how to read them); the chart chat uses it when you ask about the chart.

### Changed (full-screen chart top line on phones)
- On a phone the full-screen chart's top line wrapped and cut off (a two-line "← Trade", no
  symbol, KILL SWITCH split and clipped). It is now one tidy row: logo, ☰, ←, the symbol
  (BTC / XAUT), price and change, and a compact KILL SWITCH that always fits; on very narrow
  screens the change % and then the symbol make room first.

### Fixed (no more full-app reloads; chat button visible)
- Moving between the chart's own tab, the multi-chart window and the app (← Trade, the logo,
  ▦ Multi-chart, a symbol link in Ideas) reloaded the whole app and booted it again. It is now
  a switch in place, as between the app's own screens. The app also fetches every screen's
  file in the background after sign-in, so the first visit to a screen no longer shows
  "Loading…".
- The chart's 💬 Ask button was see-through in the HUD themes (they make plain buttons glass);
  it is now a solid accent button, in the empty corner under the price scale on wide screens.

### Changed (trend box on the chart shows both sides)
- The chart's trend box showed only "Probability of up trend". It now also shows
  "Probability of down trend" (the sell side; up and down add to 100%), the stronger side
  coloured. The table's Slow / Fast columns show each average's up / down chance
  ("0.04 / 0.96").

### Added (chat with Jarvis on the chart)
- **💬 Ask** on the chart (the Charts screen and the chart's own full-screen tab): a floating
  chat window you drag by its title bar anywhere on the screen, resize from its corner, shrink
  to its title bar or close; it remembers where you left it. Ask anything about the chart you
  are on (symbol and timeframe go with the question) or tap a chip: "Analyse this chart",
  "Buy or sell now?", key levels, smart money, trend. Jarvis reads the chart with its tools
  and answers with a clear call (BUY / SELL / WAIT, shown as a badge) with entry, stop-loss,
  target, R:R, its reasons and what would prove it wrong. 🔊 reads an answer aloud. It is a
  suggestion: the chat places no order. Price and other data questions answer free and at
  once; the rest uses the AI like the Jarvis screen.
- API: `POST /jarvis/ask` takes an optional `chart: {symbol, res}`.

### Fixed (switching symbol on the full-screen chart)
- In the chart's own tab, picking another symbol reloaded the whole page (the app booted
  again: the space loading screen, then an empty chart until the data came back). It now
  switches in place, at once, like the Charts screen.

### Added (what the app would have done with your trade)
- Jarvis tool `what_if_app` (engine/common/trading/whatif.py): takes your own last closed
  trades, also ones placed by hand on Delta itself (the platform records their fills), and
  replays each on the stored 1m candles under the app's rules with the Risk page settings as
  they are now: (A) the stop-loss and take-profit the position guard adds, (B) plus the
  trailing stop, (C) plus part profit. It shows what really happened, the worst and best
  price and the biggest one-minute spike while the trade was open, and for A / B / C where
  the app would have been out and how many dollars better or worse than you. Read only. Ask
  Jarvis: "what would the app have done with my last trade?"

### Added (leave positions opened on Delta alone)
- New Risk page switch **"Leave positions I open on Delta itself alone"**
  (`leave_external_positions`, off by default; switching it ON needs step-up because it takes
  protection away). On: a position whose newest entry order did not come from this app gets
  no stop-loss / take-profit from the position guard and no trailing or part profit from the
  "every order of yours" switches. A box ticked on that position still counts, losses still
  count in the daily loss limit, and the kill switch still closes it. Positions opened from
  the app, TradingView or a bot stay protected as before.
- Jarvis: `positions` says which position is left alone; `tighten_my_guards` may switch it
  OFF (protection back, undoable); switching it on is a `propose` card (risk_limits).

### Changed (order safety: the owner's decisions after the code review)
- **Local dead-man**: Execution now asks the bus "are you there" every 3 s on its own. Before,
  the clock only moved between messages, so one slow order (Delta retries over 30 s) could
  cancel every open order, stops included, while the bus was fine.
- **Approved orders expire**: an order that opens or adds risk and was approved more than
  60 s before Execution picks it up (Execution was down or busy) is not sent: failed with
  "expired", and the usual failed-order alert. Closes, cancels and stop moves always go.
- **Kill switch flatten cannot be lost**: Kill (app, CLI, the automatic one) stores "flatten
  wanted" with the switch (migration 0061). Execution reads it every 10 s and at startup and
  flattens until the account is flat; the bus message is only the fast path. Jarvis's kill
  sets the switch only and never the mark, so it closes nothing. A restart of Execution no
  longer flattens again once a flatten has finished.
- **Risk refuses new risk on old account data**: when the newest wallet snapshot
  (reconciliation writes one every cycle) is older than 2 minutes, orders that open or add
  risk fail the check `account_data_fresh`. Closes, cancels and stop moves are still allowed.
  Jarvis's `health` tool shows the age and a pending flatten.
- **A refused close is sent again**: the strategy runner and the live autopilot re-send a
  close that Risk or Delta refused (new key, up to 3 times, 10 s apart), then raise the
  critical alert `close.failed`, repeated every half hour while the position is open
  (engine/common/trading/closes.py).
- **Step-up to remove a stop**: cancelling the stop-loss of an open position (that order, or
  cancel-all on its symbol) needs the authenticator code. Moving a stop stays one tap; the
  kill switch never needs a code.
- **Web app split by screen**: Jarvis, Settings, Journal, Risk, Strategies, Server, Commands
  and Audit download when first opened (first download 916 KB -> 752 KB). After a deploy a
  screen whose file is gone reloads the app once.

### Fixed (whole-code review: bugs, security, unused code, speed)
Security
- **Jarvis and outside text.** After Jarvis reads outside text in a task (the `news` tool, or
  a news-triggered task), the tools that change something (`kill_switch`, `take_trade`,
  `remember`, `request_code_change`) are refused for the rest of that task, so a headline
  cannot talk it into acting. Reads and propose cards still work.
- **Jarvis's kill switch only sets the switch** (new risk is blocked; open positions and
  stops stay as they are). It no longer tells Execution to flatten: closing everything stays
  the owner's button.
- Step-up codes are throttled (wrong authenticator codes: `API_LOGIN_MAX_FAILURES` per 15
  minutes, then 429). Resuming a paused LIVE autopilot book needs step-up. Webhook bodies
  that are not JSON are no longer stored. New optional `MATTERMOST_ALLOWED_USERS` (.env):
  only these Mattermost users may use the slash commands and buttons.
Orders
- A kill message read late (after the switch was released) no longer flattens. One symbol
  missing from the product list no longer stops the flatten of the others. One failing lookup
  no longer stops reconciliation's guard and trailing for the cycle. Bot and autopilot live
  trades record the stored intent id (a retry reused the first intent but recorded a new id).
  "Is this production" falls back to `.env` when `DELTA_ENV` is not exported.
- Quick trade and the chart card: one order per press even when the first answer is lost
  (the same idempotency key until a final status), hold-to-confirm uses the newest values
  and stops when the button turns off, sizes are whole lots.
Engine
- Alerts: two different trades on one symbol inside a minute are two alerts (the de-dup
  subject now includes the publisher). Nightly exit review no longer counts the current exits
  twice (the 30-trade gate passed at 15). A failed Jarvis task is marked failed and a held
  alert released instead of staying "running". Idea and SMC paper checks count bars from
  midnight UTC like the signals (7m bars).
- Speed: OB signals are computed off the event loop; the SMC pass only walks open gaps;
  indexes for "was this alerted / traded already" (migration 0060).
Web
- The live feed serves every chart of the multi-chart at once (it kept only the last
  subscription), one ping timer per socket, marks are cleared on disconnect. The header only
  shows "kill switch on" when it is (an executed-kill event no longer flips it). Kill switch
  button on the full-screen chart and multi-chart. The ticket resets when the symbol changes;
  the Mark button rounds to the tick; the R:R box keeps what is typed.
Removed: unused helpers (`new_idempotency`, `get_l2_orderbook`, `is_indic`), unused CSS and
`SIGNAL_ACTIONS`.

### Added (the clubbed strategy)
- Tested every signal the platform makes together (OB ideas, confluence, reversals, retests,
  false breaks, FRVP, smart money 15m / 1h / 4h; 2 years of BTC 1m, 8 months of gold, after
  fees), alone and combined with the 4h trend, the 1h / 4h structure, agreement between
  sources and stop size, choosing on the first 60 % and checking on the last 40 %. Alone every
  stream loses after fees (the edge before fees is 0 to +0.1R; fees cost 0.1 to 0.4R a trade).
  One combination held on both parts: a 30m **confluence idea with the 4h trend, after the 4h
  smart money structure broke against it** (a deep pullback). As the lab trades it, BTC: 53
  trades, +0.31R per trade, profit factor 1.84, both halves positive, max drawdown 3.3R (plain
  confluence: 318 trades, -0.03R). Gold: 16 trades, +0.08R: too few to judge. Small numbers,
  picked from many combinations: measured further, not trusted yet.
- It is the strategy `club_pullback`: a row in the backtest lab ("backtest everything"), a paper
  strategy on the Ideas screen (on / off), a line in the confluence alert when it applies, and
  Jarvis's new `club` tool (where the 4h trend and structure stand, which side would qualify,
  its backtest and paper record). Paper only: it never places an order.

### Changed (a calmer smart money layer)
- Chart: only the newest marks carry words (4 breaks as CHoCH↑ / BOS↓, 2 sweeps as $, 3
  signals as BUY 2/3); older ones are bare marks, and a run of sweeps is one mark. Price lines:
  the gap the price is in plus the nearest one above and below (named once: FVG↑ / FVG↓), EQ
  for the range middle, and SMC BUY / stop / 2R; only the signal's lines keep a tag on the axis.

### Fixed (review of the smart money and debate work)
- Idea alerts and SMC paper trades were often found one whole candle late: the first look after
  a candle's close came before that candle was stored, and the candle was then marked as done.
  Now the look is repeated until the candle is there (up to 5 minutes), so alerts come at the
  close and SMC paper trades open at the signal's price (only the candle that just closed).
- A chart debate on a symbol with no candles is closed unscored after 3 days instead of waiting
  for ever (and blocking newer ones); debates without a verdict no longer count as waiting.
- A backtest run with no data for a symbol no longer shows as a result under the SMC signal.
- A SELL signal's entry line is drawn in the sell colour; SMC marks sit on the right 7m candle.

### Added (smart money and the debates, measured)
- The chart's ? Guide explains every smart money word (swing, structure, BOS, CHoCH, FVG, sweep,
  liquidity, premium / discount, OB, the SMC signal) with what to do; Jarvis explains them the
  same way (`smc_glossary` playbook). In full screen and the multi-chart the guide now opens
  over the chart: before, it sat in the closed settings column and the ? did nothing visible.
- Backtested the SMC signals on 2 years of BTC and 8 months of gold (signal's stop, 2R, fees):
  losing on every timeframe, about break-even before fees; with the 4h trend or an OB idea no
  better. Treat them as chart context, not entries.
- The backtest lab tests SMC 15m, 1h, 4h and 1h with the 4h trend ("backtest everything").
- The band's SMC row shows the newest backtest verdict and the paper record under the signal
  (losing in red); Jarvis's `smc` tool says the same.
- Fresh 15m / 1h SMC signals are paper-traded as `smc_15m` / `smc_60m` (Ideas screen: on / off;
  no alerts), so they build a live record.
- Chart debates are graded: the verdict is kept, then the plan is replayed on the candles after
  it; Jarvis's new `debates` tool and its record show how often AGREE / DISAGREE were right.

### Changed (a lighter trading band on the full-screen chart)
- Each band section (Position, New order, Daily loss limit, Nearest levels, Ideas) folds sideways
  to a one-line live summary with a click on its heading, and the band remembers it per section:
  the position as side, size and P&L; New order as small LONG / SHORT; the loss limit as $ left;
  levels as the nearest distance up and down (and active alerts); Ideas as the count and best R.
  A live OB or SMC signal row (Use, Debate) shows even when Ideas is folded. Position and New
  order start open, the rest folded. Replaces hiding Ideas on laptop-width screens.
- The Time Machine odds are a small chip (Odds 8h · L 41% · S 34%); a click opens the full
  line. The position block grows with long prices instead of running into New order.

### Added (smart money concepts and the bull vs bear debate)
- Charts: a new **SMC** layer (Show chips / the rail's **SM**), on the chart's own timeframe up to
  4h: CHoCH / BOS where structure broke, $ where liquidity was swept, dotted lines for the open
  fair value gaps near price and the range middle, and teal ▲ SMC BUY / pink ▼ SMC SELL signals
  (price back into a gap on the side of the structure; stop under / over the gap, 2R / 4R; score
  /3 for the discount / premium half and a sweep before it). Remembered per browser.
- The order card shows the newest live SMC signal with **Use** (opens the order sheet with its
  stop and 2R target; you still hold to confirm, every order goes Risk -> Execution) and
  **Debate**. A live signal (SMC or OB) now also shows on laptop widths, where the band hid
  the ideas before.
- **Debate** (on the SMC, OB and level ideas): Jarvis argues the bull case and the bear case
  for that exact trade, then gives a verdict (Jarvis screen). Its second opinion on every bot
  trade now argues both sides the same way before AGREE / CAUTION / DISAGREE.
- Jarvis: `smc` read tool (structure, last break, gaps, sweeps, latest signal), the `debate`
  playbook, and "show smart money / fvg / smc on the gold chart" (also Hindi / Kannada) as a
  screen command.

### Fixed (Jarvis answers in your language)
- Jarvis answered in the language picked for the mic (Kannada) even when you typed or spoke
  English. It now answers in the language most of your words are in: English, Hindi or
  Kannada, in their script or typed in English letters ("btc bele eshtu", "sona kaisa hai"),
  mixed questions by majority, trading words and symbols not counted, a tie in English. Screen
  command replies ("Opening …") and read-aloud answers follow the same rule, so an English
  answer is spoken with an English voice (before, a phone without a Kannada voice stayed silent).
- The wake word is heard in more of the ways the Hindi / Kannada recognizers write "Monkey"
  (ಮಾಂಕಿ, ಮನ್ಕಿ, मांकी, ...). The mic picker's English is now "English / mixed".

### Added (Time Machine odds on the chart)
- The chart's trading band (full-screen chart, multi-chart; on a phone when the band is open)
  shows "Odds, next 8 h" for its stop / target as a **Long** and as a **Short** before you pick a
  side: target first %, average R and a plain verdict; the better side gets a mark only when it
  is ahead by a real margin. It refreshes when the stop / target or symbol change, otherwise
  every 30 s (not on every tick); nothing shows without 5+ days of price history. LONG / SHORT
  then open the order sheet with the odds of that exact plan. Jarvis sees the same numbers
  (`odds_both_sides`).
- Fixed: the odds line on the ticket and the order sheet read the server's percentages as
  fractions ("target first 4130%" instead of 41%).

### Changed (screen-by-screen pass on desktop and phone)
- Every screen checked on desktop, Android and iPhone sizes: no page scrolls sideways, no
  console errors.
- Phone: all Jarvis tabs show (Lab and Code used to run off the right edge); a checkbox and its
  words stay on one line everywhere (News "Major only" had its label under the box); card
  links ("All →", "Details →") and the dead-man badge are big enough for a thumb; the
  Strategies board skips empty stages.
- Money is shown one way everywhere: "+$4.40", "−$1,234.50", "$0.00" (the leaderboard showed
  "+$4.4" and "+$0").
- Server page: up-time in hours under a day ("5 h", not "0 days").

### Added (one script for a new machine; tidy-up)
- `bash scripts/bootstrap.sh --user NAME` sets up a new Mac or Linux machine in one go: tools
  (git, uv, Python 3.12, Docker), `.env` from `.env.example` (mode 600, random local database
  and Redis passwords, Web Push keys; it never writes or prints API keys and refuses
  production), then starts the app and makes your login. Delta keys you add to `.env`
  yourself. `scripts/setup_local_mac.sh` now just runs it. A new *server* still uses
  `infra/vps/recover.sh`.
- `bash scripts/local.sh control-up` now starts every non-trading agent (alerts, setups,
  autopilot, reviewer, jarvis, news), not only the API and alerts.
- One list of agents (`engine/common/agents.py`); a test keeps the scripts, compose and the
  deployer in step with it.
- Docs: a short new `docs/HANDOFF.md`; the old running log, roadmap, acceptance runbooks and
  older changelog entries moved to `docs/archive/`; PLAN's repo tree and CI list are current.
- Faster checks: CI caches Python packages and the Playwright browser and no longer type-checks
  the web app twice; web unit tests run without a browser DOM unless they need one (11 s -> 5 s).
- `delta-rest-client` is now a dev-only package (it only proves our request signing matches).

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

## Older entries

Jarvis phase 1 and everything before it, back to Phase 1 (foundations): [docs/archive/CHANGELOG-to-2026-12-16.md](docs/archive/CHANGELOG-to-2026-12-16.md).

# Handoff: where things stand (2026-12-20)

Read this first in a new session, then PLAN.md (the spec: its §0 rules and §8 security
checklist always apply), docs/JARVIS.md (Jarvis), docs/GO_LIVE_PLAN.md (the agreed live plan)
and the top of CHANGELOG.md. History: docs/archive/ (the old running log, the first roadmap,
the phase 2-5 acceptance runbooks) and docs/archive/CHANGELOG-to-2026-12-16.md.

**Server mode (owner confirmed 2026-12-18):** the VPS runs PRODUCTION on purpose (red
"LIVE · REAL MONEY" banner). Don't flag it again. The code default stays testnet (PLAN §0);
the autopilot and Jarvis books stay paper until the owner turns each one live.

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

- Whole-code review (CHANGELOG "whole-code review"): the small, safe findings are fixed. The
  owner decided the rest on 2026-12-20 (build in this order; tick off here as each ships):
  1. Local dead-man: check the bus with its own ping, separate from order handling (it can
     fire during one slow order). Keep cancelling all orders when it really fires.
  2. Approved intents that open / add risk expire after 60 s when Execution picks them up
     (failed + alert). Closes, cancels and stop moves are always sent.
  3. Kill flatten: store a "flatten wanted" mark; Execution polls it and flattens until done.
     Jarvis's kill (switch only) never sets the mark.
  4. Risk refuses new risk when equity / positions are older than 2 min (reason + alert);
     closes, cancels, stop moves still allowed.
  5. A failed close (strategy runner, live autopilot) is retried 3 times ~10 s apart, then a
     critical alert; the trade stays open in the books.
  6. The one-minute-late bar decisions (readers drop the newest 1m candle as "forming";
     stored candles are closed): MEASURE FIRST. Re-run the lab both ways, show the owner the
     numbers, change nothing live before that.
  7. Step-up to cancel the stop of an open position; moving a stop stays one tap.
  8. Split the web bundle by screen (charts / trading first, the rest lazy).
- Clubbed strategy `club_pullback` (PLAN, "Clubbed strategy"): confluence with the 4h trend
  after the 4h structure broke against it; lab row + paper strategy; the only combination that
  held on 2 years of BTC (53 trades: still thin). Smart money (SMC) layer, its lab rows and
  paper strategies; graded chart debates. Research candles (2 years BTC 1m) are not in the
  repo: reload with `engine/scripts` history loaders if a study is repeated.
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
- Autopilot (PLAN §4.9), AI trade reviews and the market journal (§4.10-4.11), news,
  strategies + backtests (§10), TradingView webhooks, the web app and phone PWA (§7).

## Remind the owner (carried over; ask whether each is done, then drop it)

1. After this deploy: Settings > Alerts on the phone -> "P&L on the lock screen"; in a few days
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

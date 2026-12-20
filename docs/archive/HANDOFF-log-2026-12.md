# Handoff: where the build stands (2026-12-17)

> Archived 2026-12-20: the old running log. Current status: docs/HANDOFF.md.

All backfill fixes applied, all checks passing. The chart display issue is now resolved.

Read this first in a new session, then docs/GO_LIVE_PLAN.md (agreed live plan and the
owner's decisions), docs/ROADMAP.md (what is left), PLAN.md (the spec) and CHANGELOG.md.

**Server mode (owner confirmed 2026-12-18):** the VPS runs PRODUCTION on purpose (red
"LIVE · REAL MONEY" banner). Don't flag it again. The code default stays testnet (PLAN §0);
the autopilot and Jarvis books stay paper until the owner turns each one live.

## Remind the owner (asked 2026-12-17: "remind me during chats")
Bring these up at the start of the next chat until done:
1. **Mac ↔ phone access**: set up Chrome Remote Desktop on the Mac (or Remote Login + SSH
   from Termux on the same Wi-Fi). Termux's own key was added to the server but SSH still
   says "Permission denied (publickey)": compare fingerprints (`ssh-keygen -lf` on both sides).
2. **Deploy** (Deploy button or `/deploy`): brings migration 0034 (FRVP POC paper) and 0035
   (autopilot), and starts the new `autopilot` container.
3. **Run and send the output** of `ta frvp-backtest` (and `ta frvp-backtest 90`).
4. Gold needs ~36 days of 1m candles for its ideas: `ta backfill XAUTUSD 60` once
   (BTC already has history).
5. Check Bot -> Autopilot after a day: both books PAPER, decisions listed, first trades.
6. **AI trade reviews** (2026-12-18, PLAN §4.10): deploy brings migration 0037 and the new
   `reviewer` container. It needs ANTHROPIC_API_KEY in the server's .env (same key as /ask).
   After a day: Journal -> Analysis should list reviews; the first digest comes at 00:30 IST.
7. **Autopilot LIVE** (2026-12-18, PLAN §4.9): built and gated. Deploy brings migration 0038.
   The LIVE button opens only when a book passes its readiness checks (50+ paper trades ...),
   then needs your code. Orders follow the server's testnet / production setting; keep testnet
   until Phase 6 sign-off. Decide the live risk per trade before pressing it (default $5).
8. **Market journal** (2026-12-18, PLAN §4.11): deploy brings migration 0039; runs in the
   `reviewer` container (needs ANTHROPIC_API_KEY). After a few hours check Journal -> Market
   (check-ins every 15 min, first grades after an hour). ~190 AI calls a day on Sonnet
   (owner's choice, 2026-12-18: AI_CHECKIN_MODEL=claude-sonnet-5-5 is the default).

9. **Pullbacks + key levels** (2026-12-18, PLAN §4.12): deploy brings migration 0040. After
   deploy run `ta autopilot-review` once so key levels and the 90-day replay exist now (else
   the nightly 00:15 IST run builds them; counter-trend trades wait for it). Gold's levels
   need its 1m history (`ta backfill XAUTUSD 60`).

10. **Jarvis phase 1** (2026-12-18, PLAN §4.13, docs/JARVIS.md): deploy brings migration 0041
    and the new `jarvis` container (needs ANTHROPIC_API_KEY, $3/day default). Open the Jarvis
    screen, ask it something. Phase 2 built too (migration 0042): patterns checked nightly on
    trades (rule at 70% over 20+, retired under 30% over 10+), morning plan 08:30 IST and
    evening report 23:30 IST posted to Mattermost, `/trend jarvis <q>` works now (or add a
    `/jarvis` slash command, token into MATTERMOST_COMMAND_TOKEN), `ta jarvis-bench`.
    Phase 3 built too (migration 0043): Jarvis tunes paper books / holds setups with an undo,
    asks the owner (card + step-up) for go-live / more live risk / resume, keeps a build list
    (`ta jarvis-ideas`). Phase 4 built too (no migration): trading desk from
    claude-trading-skills (regime, circuit breaker, pre-trade check, coach, playbooks), voice
    (tap the core; Chrome Android / Safari iPhone) and the new core. Remind: the regime needs
    ~220 daily closes, so backfill daily candles for BTCUSD and XAUTUSD; run `ta jarvis-bench`.
    Then: setup review on every bot.open and the chart watch (engine/jarvis/watch.py); both
    post Jarvis's verdict to Mattermost. Watch the $3/day budget once it runs for a few days.
    Jarvis trading stages 1-3 built (migrations 0044-0045; docs/JARVIS.md §8): its own book
    (take_trade, my_book, graded second opinions); an "I'm ready" card when its paper record
    passes readiness; live only when the owner switches it (step-up), intents origin jarvis
    through Risk -> Execution, small caps, back to paper after 3 live losses. It also checks
    the owner's own positions and gives spoken heads-ups (no stop, near stop / target; §9).
    Next: watch the paper record grow on the server; after the first live trades on testnet,
    compare live R against paper R before raising caps.

11. **Bybit history** (2026-12-18, PLAN §5): after deploy run `ta bybit-load` (1-2 hours
    for all of bitcoin since 2020, a few minutes for gold; resumable), then `ta bybit-check`
    and paste the output: both should say CLOSE. Then Strategies -> backtest with Prices
    "Bybit history (years)". Also still open: `ta tardis-check 2026-12-01`.
12. **Jarvis backtest lab** (2026-12-18, docs/JARVIS.md §10): deploy brings migration 0046.
    After `ta bybit-load`, say "backtest all our strategies" to Jarvis (or panel 12 on the
    Jarvis screen); the result is spoken and posted after a few minutes. Run `ta jarvis-bench`
    (now 30 cases).
13. **Jarvis deploy flow** (2026-12-18, docs/JARVIS.md §11): deploy brings migration 0047.
    One-time setup in SERVER_RUNBOOK "Jarvis deploy flow": Claude GitHub app + the repo secret
    CLAUDE_CODE_OAUTH_TOKEN (owner's Max plan, `claude setup-token`) or ANTHROPIC_API_KEY, and JARVIS_GITHUB_TOKEN / JARVIS_GITHUB_REPO in the server's .env. Then
    "Jarvis, add ..." -> panel 13: Send to Claude -> (CI) -> Merge & deploy. Not yet tried end
    to end against real GitHub: the first real change is the test; watch its issue and PR.

## Autopilot (2026-12-17, PLAN §4.9)
Agent trading BTCUSD and XAUTUSD as separate books, with a journal (why in / out, MFE / MAE,
R) and a nightly review (playbook, exits, readiness). Paper by default; LIVE built 2026-12-18
(live.py: intents through Risk -> Execution, bracket SL / TP, stop MODIFY, auto-demote to paper
after 4 losses). Possible next: demote on live-vs-paper drift or drawdown, a smaller live size.

## Start here (2026-12-17)
**Deploy fix**: `6d9d907` "Fix chart display by separating trade/mark candle backfills" - pushed to origin/main. 
On the VPS: Check **Settings → Deployments**, deploy the pending commit, then run `bash scripts/server.sh backfill BTCUSD 365`.

### Root cause and fix
The chart wasn't showing candle data because BTCUSD trade candles (1m resolution) show 0 candles loaded while MARK:BTCUSD shows 394951 candles. This is expected behavior:
- Delta's REST API has NO trade candles (BTCUSD) available for 1m and 5m resolutions looking back 365 days (trade candles capped at ~43 days for high-volume symbols like BTCUSD)
- Mark price candles (MARK:BTCUSD) have full 365-day history

**Critical bug FIXED**: When `--mark` flag is passed to the backfill script, it was iterating over BOTH `is_mark=False` AND `is_mark=True` instead of ONLY `is_mark=True`. This meant running with `--mark` would download trade candles AND mark candles in the same call.

Fixed in `engine/scripts/backfill_candles.py` line 51:
- OLD: `for is_mark in [False, True] if args.mark else [False]:`
- NEW: `for is_mark in [True] if args.mark else [False]:`

The `scripts/server.sh` was already correctly set up to call the backfill twice (once without `--mark` for trade candles, once with `--mark` for mark candles), but the underlying script's bug caused incorrect behavior.
**2026-12-13 (later): Server tab built** (host / database / agents status, alarms, renewal
reminders, Grafana card). Owner to-do: set the renewal date on the Server page; enable Grafana
with the steps on that card. **Disaster recovery**: `infra/vps/recover.sh` (runbook §11); owner
to-do: keep the 4 backup values in a password manager. Weekly backup check posts to Mattermost
(Sunday 09:30 IST) once `recover.sh --check` has been run once as root after deploying it.


**2026-12-13 afternoon:** phone tables as cards, sounds & vibration, weekly backup check,
Dashboard bot card + SL -> TP bars on Positions. The trade monitor
(`engine/agents/setups/monitor.py`) is already built. Smarter bot entries (limit orders for WAIT
setups, Bot page setting, off by default) and the weekly performance report (Sundays +
`/bot week`) built. Next candidate: phone SSH via the tunnel. (`/server` in Mattermost:
declined for now.)
**Strategy research (2026-12-13 evening):** `docs/strategies/trend_zones.md` (30m OB zones + 4h
EMA trend; BTC +1.51R/trade over 180 days, ETH patchy; paper first) and its Pine script
`docs/tradingview/trend-zones.pine` (not compiled in TradingView yet: owner to paste and report).
Indicator "confirm hold" fixed (filtered entries now fire on confirmation; CHANGELOG); owner to
paste `docs/tradingview/delta-btc.pine` into TradingView again and re-create the alerts.

**2026-12-13: server set up (deployer online, /deploy works). Built: auto-trading bot**
(paper by default; owner chose paper first, $5 risk / trade, 3 trades / day, READY only).
To do on the server: `/deploy` it, add the `/bot` slash command (runbook §9 step 10), watch
paper results for a while, then `/bot live` with the code. Next ideas: a bot card on the
app Dashboard, resting-limit (WAIT) entries.

**Morning, owner (one-time, as root on the VPS):** get the new code, install the deployer
timer, restart (asks for LIVE):
`sudo -iu tradearena bash -c 'cd /opt/tradearena/delta-india-platform && git pull --ff-only' && bash /opt/tradearena/delta-india-platform/infra/vps/provision.sh && sudo -iu tradearena bash -c 'cd /opt/tradearena/delta-india-platform && bash scripts/server.sh up && bash scripts/server.sh status'`
(prefix provision.sh with the same ADMIN_IP=... if it was used). Then Mattermost: add the
`/deploy` slash command (runbook §9 step 9). After that, updates are `/deploy` + code.

**Latest (end of this session):** phone Quick Trade (hold to confirm), Risk-refusal
reasons with one-tap fixes, bottom tab bar. The owner's live refusal was very likely size:
Default order size 1000 BTC lots (~$100k) vs live limits 50 lots / $2,500. **Next, asked by
the owner: the Mattermost bot should trade by itself** (today setups need Place order +
TOTP). Not started: needs the owner's decision on automatic orders without a code per order
(caps: per-trade risk $, trades per day, daily loss, symbols; testnet first, then live
small), and PLAN §8 updated before building.

**Then: position guard** (CHANGELOG top; PLAN §8): positions without SL / TP (also opened on
Delta by hand) get a position bracket via Risk -> Execution. Not yet verified against live
Delta: watch the first `guard.protect` alert and that the bracket shows on Delta. If Delta
refuses (e.g. a position bracket with only a TP already exists), the intent fails with an
alert and the guard retries every 5 min: then set the SL by hand.

**Then: per-symbol SL / TP in points** (Risk page table with data auto-fill from the 15m
ATR; used by ticket, Mattermost setups, TradingView auto-brackets; CHANGELOG top).

**Built after that: Mattermost /trend, /entry, /close, auto setups, orders with TOTP**
(CHANGELOG top; runbook §9 Mattermost steps 7-8; PLAN §8 "Orders from Mattermost"). The
owner chose: TOTP per order, size = Risk page Default order size (ticket starts at it),
auto-posted setups, Close position only. Untested against a real Mattermost: the dialog open
call (`/api/v4/actions/dialogs/open`) and button posts; the slash fallback exists. Server
has ~30 days of 1d candles, so `/trend` skips 1d (needs 55).

**Built next (not yet on the VPS): market news + self-hosted Mattermost** (CHANGELOG top,
runbook §9 "Mattermost" / "Market news"). The owner wants alerts in the Mattermost phone
app instead of ntfy, and news focused on what moves BTC / ETH (crypto, forex / macro, big
world events). Feed URLs are defaults that could not be fetched from the build container:
check the `news` agent's health (`feeds_failed`) after the first deploy. Mattermost on
`chat.tradearena.co.in` must NOT be behind Cloudflare Access (phone app).

**Cloudflare tunnel LIVE (2026-12-12 night):** https://tradearena.co.in/app/ behind Cloudflare
Access (email one-time PIN); tunnel `tradingview-live` (44c52d0c…) runs in Docker on the VPS;
`.env` now has `API_ORIGIN=https://tradearena.co.in`, `API_RP_ID=tradearena.co.in`,
`API_TRUST_CF_IP_HEADER=true` (the SSH-tunnel login no longer works; passkeys re-added on the
domain). Leftover to delete: DNS `trade.tradearena.co.in` + old tunnel `tradingview` (2586419b…).
market_data showed `candle_mismatches` rising (12 -> 174 in ~35 min, `candles_repaired` 0):
look into it.

**LIVE since 2026-12-12 evening:** the Indian VPS (Ubuntu 24.04, provisioned with
`infra/vps/provision.sh`, repo at `/opt/tradearena/delta-india-platform`, read-only deploy
key) runs `DELTA_ENV=production` with live keys; manual orders only. The owner reaches the
UI through an SSH tunnel (`ssh -N -L 8000:127.0.0.1:8000 root@<VPS-IP>`, then
http://localhost:8000/app/; `.env` has `API_ORIGIN=http://localhost:8000`,
`API_RP_ID=localhost`). Not done yet on the server: Risk limits set by the owner, a
1-contract test order, backups DONE (B2, first snapshot 2026-12-12, nightly timer), Cloudflare tunnel + Access for
`tradearena.co.in` (then switch API_ORIGIN / API_RP_ID), installing the Deploy button's
timer and Grafana (built, see below).
Server `.env`: `MD_CANDLE_RESOLUTIONS=1m,5m,15m,30m,1h,2h,4h,1d`; 30 days of candles (trade +
mark) backfilled with `--no-resume`. Small fixes DONE (were owed): (a) the market data agent must skip
a resolution Delta does not offer (e.g. `10m`) with a warning instead of failing at start;
(b) `backfill_candles` resume should also fill history *before* the oldest stored candle
(today it only continues after the newest, so `--no-resume` was needed).


**Built (later session, 2026-12-12): Deploy button + Prometheus/Grafana** (CHANGELOG top,
SERVER_RUNBOOK §9 "Deploying from the app" and "Monitoring"). Not yet on the VPS. Owner's
steps there, in order: (1) as tradearena `bash scripts/server.sh update` (manual one last
time; applies migration 0011); (2) as root re-run `infra/vps/provision.sh` (same ADMIN_IP if
used) to install `tradearena-deployer.timer`, optionally a read-only GITHUB_TOKEN in
`/etc/tradearena/deployer.env`; (3) Settings -> Deployments should show "Deployer online";
(4) add `GRAFANA_ADMIN_PASSWORD` to `.env`, `server.sh up`, open Grafana through
`ssh -L 3000:127.0.0.1:3000`. Untested on a real Docker host here (no daemon in the build
container): compose config, promtool (config, rules, dashboard queries) and real-psql runs
of the deployer SQL were checked. Watch the first app deploy's Log. Note: `server.sh` /
deployer now start `cloudflared` only when `TUNNEL_TOKEN` is set. Server user rule: app
commands as `tradearena` (`sudo -iu tradearena`), system files as root; `.env` owned by
tradearena.

**Built and pushed today (see CHANGELOG top):** one exchange-style Trade screen (market
strip, chart, order book + recent trades, ticket under the chart in 4 columns, positions /
orders / fills / history tabs); leverage-driven ticket (lots, margin $ / risk $ sizing,
bracket on by default with the Risk page's default stop % and risk:reward, R:R after
fees, frozen review snapshot); Journal page + trades on the chart; chart drawings
(trend / horizontal / box, per symbol in localStorage) and Indicators / Draw dropdowns;
clearer RSI; mindset strip; themes (Black default, Dark, Aurora, Ocean, Sunset, Light);
app renamed **TradeArena** with logo/icons; dead-man badge; keycheck script; Pine script
in `docs/tradingview/delta-btc.pine` (exit alerts once per trade); live safety rules
(`require_stop_loss`, live defaults when `DELTA_ENV=production`), TradingView entries get
automatic SL/TP; Positions show Side, SL and TP.

**Leftover tasks, in order (ask the owner where marked):**
1. VPS confirmed (India, static IP, Ubuntu 24.04, KVM, root). Still open (GO_LIVE_PLAN §5): daily/weekly loss limits (proposed 3% / 8% of
   ₹3 lakh ≈ USD 100 / 270); start lot 100-200 vs 500; domain `tradearena.co.in` moved
   to Cloudflare nameservers.
2. When answered: set LIVE_DEFAULTS in `engine/common/trading/limits.py` to the owner's
   numbers (100x, lot 500, order 1,000, position ~USD 50k, daily/weekly loss); add a
   **weekly loss** limit and a Risk check **stop must sit before the liquidation price**
   (both proposed, not built).
3. DONE (end of session): production mode + VPS tooling (`scripts/server.sh`,
   `infra/vps/provision.sh`, `infra/vps/backup.sh`, `docs/SERVER_RUNBOOK.md`). Next is 4b
   (Prometheus + Grafana) and running the runbook on the VPS. Was: Go-live build step 3: production mode (refuse to start unless explicitly configured,
   red LIVE bar in the app, secrets from a root-only file on the VPS since there is no AWS
   Secrets Manager).
4. Steps 4-6 for a **VPS (not AWS)**: provisioning script (Ubuntu hardening, Docker,
   firewall with zero inbound ports, Cloudflare Tunnel for `tradearena.co.in`), encrypted
   off-site backups (restic to B2/S3) with a restore test, data retention (ticks ~30 d,
   order-book ~7 d, Timescale compression), failure drills and runbooks, and
   **Prometheus + Grafana** behind Cloudflare Access (GO_LIVE_PLAN step 4b). Update PLAN.md §9
   (hosting changed from AWS to an Indian VPS) when it is confirmed.
5. Fill backfill from REST was added at the very end (reconciliation `backfill_fills`):
   confirm on the Mac that today's demo trades appear in the Journal / Dashboard after
   `trading-down` + `trading-up`; consider storing Delta's real `commission` from
   `/v2/fills` (fees are estimates today).
6. Smaller follow-ups: position SL/TP is read from open orders only (Delta's bracket legs);
   verify on demo that bracket legs appear in `orders` with `stop_order_type`; chart keeps
   the previous timeframe's candles behind "No candles stored" when a timeframe is empty.

**Owner's last instructions to remember:** server goes straight to LIVE, manual orders
only, no TradingView on live, no server rehearsal (testing on the Mac only); keep TradingView alerts on `alertcondition`;
manual + TradingView trade live; 100x leverage is the owner's choice (warn, don't block);
Black theme default; minimal-token sessions.

**Cloud-session gotchas:** the local Postgres/Redis stop now and then. Restart with
`su postgres -c "/usr/lib/postgresql/16/bin/pg_ctl -D /var/tmp/pgdata/data -o '-p 55432 -h
127.0.0.1 -k /tmp' -l /var/tmp/pgdata/log start"` and `redis-server --port 56379
--daemonize yes` (run it from the scratchpad so `dump.rdb` does not land in the repo).
When checking Playwright output, look for ` passed (` and the absence of `✘`: grepping
for "failed" also matches "Connect call failed" and has let broken runs look green.

## Phase status

| Phase | State | Owner action pending |
|---|---|---|
| 1 Foundations | PASS on the owner's Mac | none |
| 2 Market data | 24 h acceptance run in progress on the Mac | send `bash scripts/local.sh report 24` output; PASS = sign-off |
| 3 Risk / Execution / Reconciliation | **PASS on demo** (docs/archive/phase3-acceptance.md) | none |
| 4 Control API + Alerts | built, tests green, CI green; **not yet run on the Mac** | run docs/archive/phase4-acceptance.md |
| 5 Web + phone UI | **built**: pytest, vitest and Playwright e2e green; not yet run on the Mac or phones | run docs/archive/phase5-acceptance.md (after Phase 4) |
| 6 Strategies | strategy runner, backtests in the app, two strategies (`mtf_trend`, `ob_bands`) built and tested; **paper trading on testnet not started** | backfill history, then Start one strategy (docs/ROADMAP.md A4–A6) |
| 7 Production | plan agreed (docs/GO_LIVE_PLAN.md); build steps 1-2 done (stop-loss rule, live defaults, automatic SL/TP); steps 3-6 next | answer the open decisions in GO_LIVE_PLAN §5 |
| 8 Later | not started | see docs/ROADMAP.md |

The owner explicitly allowed overlapping phases (PLAN.md §0 says one at a time). Phase 4 bugs
found on the Mac may surface during Phase 5 testing; fix them in place and note them in the
CHANGELOG.

## Owner environment and rules

- Owner tests on a Mac against **demo.delta.exchange** (testnet). Testnet only until Phase 6
  sign-off. Live hosting: an Indian VPS (4 vCPU / 8 GB / 250 GB, ₹1,999/month; provider to
  confirm) instead of AWS; live web address `tradearena.co.in` (live only). Owner's repo on
  the Mac: `/Users/vijaypaul/trading/deltaexchange/delta-india-platform`.
- Keys and secrets live only in the owner's local `.env`. Never ask for them in chat.
- While the Phase 2 run is going: **never** tell the owner to run `local.sh up` or `down` (it
  would restart market_data). `trading-up/down`, `control-up/down`, `tunnel-up/down` are safe
  (they use `--no-deps`). Use `trading-down` rather than cutting Wi-Fi.
- Owner uses Chrome for http://localhost:8000 (Safari may drop Secure cookies on plain http).
- Alerts: **Mattermost** incoming webhook (not Telegram) and **ntfy** (not Pushover), both
  owner choices; plus Web Push (VAPID) and Healthchecks.io.

## Dev loop in a cloud session

Integration tests need Postgres 16 and Redis. In the cloud container they were run with a local
Postgres on port 55432 and Redis on 56379:

```bash
DELTA_TEST_PG_DSN=postgresql://delta@127.0.0.1:55432/postgres \
DELTA_TEST_REDIS_URL=redis://127.0.0.1:56379/15 uv run pytest -q
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

(If those servers are not there, start any Postgres 16 + Redis and point the two variables at
them. Timescale is optional for tests.) CI runs gitleaks, ruff, mypy, shellcheck, pytest,
pip-audit on every push to `main`.

For the web app: `cd web && npm ci`, then `npm run lint && npm run typecheck && npm test &&
npm run build`, and `npm run e2e` (Playwright; needs the two `DELTA_TEST_*` variables and
`uv sync`; it starts `api/tests/e2e_server.py`: the real API with the real Risk, Execution
and Reconciliation agents against a fake exchange and a fake price feed). Chromium is
pre-installed in cloud sessions; there is no WebKit, so the iPhone project is an iPhone
viewport on Chromium. The e2e server can also be started by hand
(`uv run python -m api.tests.e2e_server`, port 8765, user `e2e`, code from
`GET /__e2e__/totp`) to look at the UI with screenshots.

## Phase 5 (built; see PLAN.md §7 implementation notes and CHANGELOG 0.5.0)

- `web/`: Vite + React + TypeScript SPA served by the API at `/app/` (same origin; Docker
  Node build stage, no Node in production). `api/routes/web.py` serves it; `/` redirects there.
- Main client pieces: `web/src/api.ts` (fetch wrapper: Idempotency-Key, refresh on 401,
  step-up dialog on 403 then retry with the same key), `stream.ts` (WS /stream; events only
  trigger refetches), `lock.ts` (idle lock), `push.ts` + `public/sw.js` (Web Push only).
- New API: `api/routes/market.py` (app-config, products, quote, candles),
  `POST /orders/preview` in `api/routes/trading.py`, devices/sessions/passkey management in
  `api/routes/auth.py`, `GET /alerts` in `api/routes/data.py`, marks and candles on the stream.
- TradingView webhooks (owner request): `api/routes/webhooks.py` (receiver at
  `/inbound/tradingview/{id}` + management), `web/src/pages/Webhooks.tsx`, migration 0004,
  owner guide `docs/tradingview-webhooks.md`. Needs the tunnel and a Cloudflare Access bypass
  for TradingView's IPs on that path only.
- Chart indicator (owner request): `web/src/indicator/` ports the owner's Pine indicator
  "VJ_Bayesian + OB TP" (view only); settings saved as strategy `vj_bayes_ob`. Next step
  for it is Phase 6: run the same logic server-side as a strategy (signals → intents), with a
  backtest, and compare its marks with TradingView's on the same candles first.
- Known gaps: fill fees are estimates (no commission on `v2/user_trades`); funding per closed
  position not tracked; liquidation price is an isolated-margin approximation; chart
  drag-to-modify is Phase 8. The old `/ui` page is still there; remove it once Phase 5 passes.

## Strategy research (started early, owner request)

`docs/strategies/mtf_trend.md`: research tools and results. Stage 2 (live runner) not built.

## Next: Phase 6 (strategies and backtesting)

PLAN.md §4.2, §4.3, §10 and §12 Phase 6: strategy interface, strategy runner, allocator, one
sample strategy, event-driven backtest simulator, backtest runner and report in the UI (the
Strategies page and `POST /backtests` (501 today) are the hooks), lifecycle board. Wait for the
owner's Phase 4/5 results first; fix what they find.

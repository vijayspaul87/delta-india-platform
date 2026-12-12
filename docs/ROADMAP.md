# Roadmap: what is still needed (2026-12-12)

Where the platform stands, and what is left before it can trade real money. In order; each
item says who does it. Testnet only until the gates in section C are passed.

## A. Finish testing what is built (owner, on the Mac)

| # | What | How |
|---|---|---|
| A1 | Phase 2 sign-off (24 h market data) | `bash scripts/local.sh report 24`, send the output |
| A2 | Phase 4 acceptance (API, alerts, tunnel) | docs/phase4-acceptance.md |
| A3 | Phase 5 acceptance (web + phone) | docs/phase5-acceptance.md |
| A4 | Backfill history for backtests and the chart indicator | backfill command in docs/strategies/mtf_trend.md (180 days, `--mark`) |
| A5 | TradingView alerts on delta-btc (alertcondition, 4 alerts) | docs/tradingview-webhooks.md; check the webhook Log for a week |
| A6 | Strategy runner on testnet: start `ob_bands` (BTCUSD) or `mtf_trend` (ETHUSD), never the same symbol as the TradingView alerts | Strategies page → Start; watch Activity and the daily summary for 2–4 weeks |

## B. Build next (Claude, in this order)

| # | What | Why |
|---|---|---|
| B1 | Live vs backtest comparison on the Strategies page: the runner's trades next to a backtest of the same days | PLAN §12 Phase 6 acceptance; shows whether live matches the research |
| B2 | Per-strategy PnL (realized, fees estimate, win rate, R) from its fills | judge each strategy on its own |
| B3 | Funding payments per position (Delta funding history) | closed-trade PnL is gross of funding today |
| B4 | Walk-forward / robustness report in the backtester (rolling windows, parameter sensitivity, Monte Carlo of trade order) | PLAN §10 step 3; the current results are one 180-day period |
| B5 | Webhook ↔ strategy symbol clash warning (refuse a webhook order on a symbol a running strategy trades, or warn) | they net into one Delta position |
| B6 | Allocator agent (PLAN §4.3): portfolio risk across strategies | only needed with several strategies live at once |
| B7 | Chart: drag order lines to modify (PLAN §7, Phase 8) | convenience |

## C. Before any real money (gates)

The agreed plan (servers, costs, build steps, owner decisions) is in
[`GO_LIVE_PLAN.md`](GO_LIVE_PLAN.md).

1. Phase 6 acceptance: a strategy paper-traded on testnet for 2–4 weeks, live results within
   the backtest's range (B1).
2. Phase 7: production hosting (below) and the security checklist (PLAN §8) all ticked.
3. Production keys: trade permission only, **withdrawals never enabled**, IP-whitelisted to
   the Mumbai server; separate read and trade keys; rotation runbook.
4. Start live at minimum size (`live_small`), with tight risk limits and the kill switch tested.

## D. Production hosting (Phase 7)

| # | What |
|---|---|
| D1 | AWS ap-south-1 (Mumbai) EC2 with an Elastic IP (Delta India only whitelists Indian IPs); Terraform in `infra/terraform` |
| D2 | Secrets in AWS Secrets Manager + KMS, fetched with the instance role (no keys on disk) |
| D3 | Postgres backups to S3 (versioning + Object Lock), nightly snapshot; restore tested |
| D4 | Cloudflare Tunnel + Access on the server instead of the Mac (no inbound ports) |
| D5 | CloudTrail, GuardDuty, unattended upgrades, containers read-only/non-root (mostly done) |
| D6 | CI: Trivy image scan, Semgrep/CodeQL, Dependabot; deploy via CI only, manual approval for prod |
| D7 | Failure drills: restart mid-order, WebSocket drop, API errors, rate-limit bursts, Mac/server reboot |
| D8 | Incident runbook rehearsal: kill switch → revoke keys → rotate secrets → snapshot |

## E. Known limitations today

- Everything runs on the Mac: if it sleeps, alerts and strategies stop (positions keep their
  exchange stops; TradingView alerts in that time are lost).
- Testnet prices differ from production; testnet trade candles have unrealistic spikes (mark
  price is used for research and stops).
- Fill fees are estimates (the fill feed has no commission); funding is not in closed-trade PnL.
- Liquidation price is an isolated-margin approximation.
- TradingView `alert()`-function alerts did not fire on the owner's account; the setup uses
  `alertcondition()` alerts with target actions instead.

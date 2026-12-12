# Go-live plan (live trading on Delta Exchange India)

Agreed with the owner on 2026-12-12. Nothing trades real money until every gate below is
passed (PLAN.md §0: testnet only until Phase 6 is signed off; §8 security checklist).

Short demo balance: Delta's demo site has **Reload Wallet** (top right). Use it to practise
full-size lots on testnet; going live is not needed for that.

## 1. Servers

| Where | Runs | Why |
|---|---|---|
| Owner's Mac (as today) | **Testnet**: development, rehearsals, trying ideas | free; mistakes cost nothing |
| One AWS EC2 in **ap-south-1 (Mumbai)** | **Live only** | Delta India accepts only Indian IPs on API keys; live needs 24/7 and a fixed IP |

- Live and testnet never share a server (one config/key/webhook mix-up would send test
  traffic to the real account).
- Optional later: a small separate testnet server (~USD 12-15/month) if testnet strategies
  must run while the Mac sleeps.

**Size:** 2 vCPU / 8 GB (t4g.large), 100 GB gp3, Elastic IP. Load is light (Postgres +
Timescale, Redis, ~8 small services, the web app); heavy backtests stay on the Mac.

**Cost (estimate, confirm in the AWS pricing calculator for Mumbai):** about USD 60-80/month:
instance ~40-55, disk ~9, public IPv4 ~4, backups + Secrets Manager + KMS + GuardDuty ~5-10.

## 2. Running both

- One codebase on `main`. Changes go to testnet on the Mac first, soak there, then deploy to
  live through a manually approved deploy.
- Fully separate: database, Delta keys, web address (e.g. `trade.<domain>` behind
  Cloudflare Access), TradingView webhooks (a test alert can never reach the real account).
- The live app shows a permanent red **LIVE - REAL MONEY** bar.

## 3. Build before any real money (Claude)

| # | What | Status |
|---|---|---|
| 1 | **Live safety rules in Risk**: every new-risk order needs a stop-loss (bracket) on live; strict live default limits (leverage <= 10x, small size, small daily loss); turning those off needs step-up | done (see CHANGELOG) |
| 2 | TradingView entries get an automatic stop-loss and take-profit (Risk page: risk:reward and default stop %) | done (see CHANGELOG) |
| 3 | Production mode: refuses to start unless explicitly configured; LIVE banner in the app; on the VPS the keys live in a `chmod 600` `.env` on an encrypted disk (no AWS Secrets Manager) | done (see CHANGELOG) |
| 4 | Server setup (Indian VPS, owner decision; replaces the AWS/Terraform plan): Ubuntu 24.04 hardening, Docker, firewall with zero inbound ports (SSH only via Cloudflare Tunnel or a restricted IP), Cloudflare Tunnel + Access for `tradearena.co.in`, encrypted disk, nightly encrypted off-site backups (restic to B2/S3) with a tested restore, unattended upgrades; deploy from `main` with a manual approve step | scripts done (`infra/vps/`, `scripts/server.sh`, `docs/SERVER_RUNBOOK.md`); run on the VPS when bought |
| 4b | **Monitoring: Prometheus + Grafana** on the VPS, reachable only through Cloudflare Access (like the app): agents export metrics (exchange latency and errors, feed reconnects, repaired candles, clock jumps, order intents / rejects / fills, PnL, dead-man state) plus node-exporter (CPU, memory, disk) and Postgres/Redis exporters; dashboards provisioned from the repo; Grafana alerts (disk > 80%, feed down, error rate) routed to the existing ntfy / Mattermost. Fits in 8 GB RAM. (Compared with a ChatGPT-suggested stack on 2026-12-12: the rest of the design stays as is: Cloudflare Tunnel instead of Caddy (zero open ports), Vite SPA instead of Next.js (strict CSP, no Node server), plain Python services instead of LangGraph (no LLM in the order path).) | Built 2026-12-12 (agents' heartbeat numbers exported generically; Prometheus rules alert through the ALERTS stream instead of Grafana alerting) |
| 5 | Data housekeeping: raw trades ~30 days, order-book snapshots ~7 days, candles kept (compressed) | |
| 6 | Failure drills on the server (restart mid-order, network drop, exchange errors, reboot) and runbooks (kill switch -> revoke keys -> rotate secrets) | |

## 4. Order of go-live

1. **Now:** reload the demo wallet; finish the open checks (ROADMAP §A: 24 h data report,
   TradingView alerts for a week, a strategy paper-trading for 2-4 weeks).
2. **Build** items 1-5 above, tested on the Mac's testnet.
3. **Server dress rehearsal:** the Mumbai server runs against **testnet** for a few days.
4. **Live at minimum size** (e.g. 1-50 contracts) for 1-2 weeks, with a daily loss limit the
   owner is genuinely fine losing.
5. **Scale up in steps**, e.g. double size only after 30+ trades positive after fees.
   500-contract lots are the destination, not the start.

## 5. Decisions so far (2026-12-12)

| # | Decision | Owner's answer | Notes |
|---|---|---|---|
| 1 | Hosting | Indian VPS candidate: 4 vCPU / 8 GB / 250 GB NVMe, ₹1,999/month (+₹150 setup) instead of AWS | Specs fine. Confirmed by the owner 2026-12-12: in India, static IPv4, Ubuntu 24.04 64-bit, KVM, full root (4 core / 8 GB / 250 GB NVMe / 1 Gbps). Setup: docs/SERVER_RUNBOOK.md. Without AWS: keys in a root-only file on an encrypted disk (no Secrets Manager), encrypted off-site backups (B2/S3) |
| 2 | Capital | ₹3 lakh (~USD 3,400) | Open: daily and weekly loss limits (proposed 3% ≈ USD 100 / 8% ≈ USD 270) |
| 3 | Leverage | 100x | One 500-contract lot ≈ USD 24k notional, ≈ USD 240 margin, liquidated after ~0.5%; ~USD 28 fees per round trip. Proposed: start at 100-200 contracts; stop must sit before the liquidation price (new check) |
| 4 | What trades live | Manual + TradingView | Build step 2 (automatic stop-loss and 1:2 take-profit on alert entries) is required before live |
| 5 | Domain | **tradearena.co.in**, live only | Live app at `https://tradearena.co.in` behind Cloudflare Access; TradingView live webhooks at `https://tradearena.co.in/inbound/tradingview/<id>`. The domain's nameservers move to Cloudflare (free plan). Testnet stays on its own address, never this domain |

**Owner decision (2026-12-12, later):** no testnet dress rehearsal on the server and no
TradingView on live: all testing stays on the Mac; the server goes straight to live with
**manual orders only**. This waives the PLAN §12 Phase 6 gate (paper strategy) and the
server rehearsal; the safety rules (stop-loss required, live limits, kill switch, dead-man)
still apply.

## 6. From the owner

**Decisions (open):**
1. AWS at about USD 60-80/month?
2. Capital for the live account; maximum acceptable loss per day and per week.
3. Starting leverage cap (recommended <= 10x: at 100x a ~0.5% move liquidates and fees are
   ~10% of margin per round trip).
4. What trades live first: manual, TradingView alerts, a strategy (suggested: manual +
   TradingView with automatic stops; strategies after paper results).
5. Domain for the live web address (on Cloudflare).

**Only the owner can do (exact steps given when we get there):**
- AWS account with MFA on root; run the Terraform commands from the Mac.
- Delta India production account: KYC, 2FA, anti-phishing code.
- Production API keys created **after** the server IP is known: one read key and one trade
  key, **withdrawals never enabled**, both whitelisted to that IP; entered straight into AWS
  Secrets Manager, never in chat.
- Cloudflare tunnel for the server and an Access policy for the live address.
- Taxes: GST on fees (18%) and Indian VDA income/TDS rules may apply; check with an
  accountant.

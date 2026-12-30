# Live server runbook (Indian VPS, Ubuntu 24.04)

How to set up, run and recover the live TradeArena server. Plan and decisions:
`docs/GO_LIVE_PLAN.md`. The server first runs against **testnet** for 2-3 days (dress
rehearsal); only then are production keys added.

## 1. Before you start

- VPS: Ubuntu 24.04, **in India**, fixed IPv4, KVM, root access, 4 vCPU / 8 GB / 250 GB.
- `tradearena.co.in` on Cloudflare (nameservers changed, domain "Active").
- An SSH key on your Mac (`ls ~/.ssh/id_ed25519.pub`; if missing:
  `ssh-keygen -t ed25519`). Add it to the VPS in the provider's panel when ordering.

## 2. Provision (once)

```bash
ssh root@<VPS-IP>
```

```bash
git clone https://github.com/vijayspaul87/delta-india-platform.git /root/ta-setup && cd /root/ta-setup
```

```bash
ADMIN_IP=<your home IP> bash infra/vps/provision.sh
```

(Leave out `ADMIN_IP=...` if your home IP changes often; SSH is then rate-limited instead.)
It installs updates, the firewall (nothing open except SSH), fail2ban, Docker, the
`tradearena` user and the nightly backup timer. Keep the SSH window open and test a new SSH
login in a second window before closing it.

## 3. Get the app

```bash
sudo -iu tradearena
```

```bash
cd /opt/tradearena && git clone https://github.com/vijayspaul87/delta-india-platform.git && cd delta-india-platform
```

(The repository is private: use a GitHub deploy key or a fine-grained read-only token for
this clone.)

## 4. The .env file (secrets stay on the server)

Create `/opt/tradearena/delta-india-platform/.env` from `.env.example`, then lock it:

```bash
chmod 600 .env
```

Dress rehearsal values: `DELTA_ENV=testnet` with your **testnet** keys, new random
`POSTGRES_PASSWORD` / `REDIS_PASSWORD`, `API_ORIGIN=https://tradearena.co.in`,
`API_RP_ID=tradearena.co.in` (passkeys), `API_COOKIE_SECURE=true`, the tunnel
token (step 5) and your alert settings. Never paste keys into chat.

## 5. Cloudflare Tunnel and login screen

Cloudflare dashboard → Zero Trust → Networks → Tunnels → Create (cloudflared) → name
`tradearena-live` → copy the token into `.env` as `TUNNEL_TOKEN`. Public hostname:
`tradearena.co.in` → `http://api:8000`. Then Access → Applications → add
`tradearena.co.in` with a policy allowing only your email, plus the bypass for TradingView's
IPs on `/inbound/tradingview/*` (as in `docs/tradingview-webhooks.md`).

Pitfalls seen on the first setup: copy only the token, never run Cloudflare's "install
connector" command (a second connector on the Mac or the host gets half the visitors and
answers 502); delete any old A/AAAA record for the domain (registrar parking IPs give 522
after the Access login) so the root record is the tunnel; the tunnel route is HTTP `api:8000`.
Then in `.env`: `TUNNEL_TOKEN`, `API_ORIGIN=https://<domain>`, `API_RP_ID=<domain>`,
`API_TRUST_CF_IP_HEADER=true`, and `bash scripts/server.sh up`. Passkeys made on `localhost`
do not work on the domain: sign in with TOTP and add them again.

## 6. Backups

Create a private Backblaze B2 bucket and an application key limited to it. As root, fill
`/etc/tradearena/backup.env`: `RESTIC_REPOSITORY=b2:<bucket>:tradearena`,
`RESTIC_PASSWORD` (`openssl rand -base64 32`; keep a copy in your password manager:
without it the backups cannot be read), `B2_ACCOUNT_ID` (keyID) and `B2_ACCOUNT_KEY`
(applicationKey). Test:

```bash
sudo /usr/local/sbin/tradearena-backup
```

**Restore test (do once):** `restic restore latest --target /var/tmp/restore-test` (with
`/etc/tradearena/backup.env` loaded), then
`pg_restore --list /var/tmp/restore-test/var/tmp/*/delta.dump | head`.

## 7. Start (dress rehearsal on testnet)

```bash
bash scripts/server.sh up
```

```bash
bash scripts/server.sh add-user vijay
```

Open `https://tradearena.co.in`, sign in, check the header (DEMO / TESTNET, Dead-man on).
Run 2-3 days, then `bash scripts/server.sh report 24` must PASS. Failure drills: reboot the
VPS mid-position (`sudo reboot`), stop the network for a minute, `docker restart` an agent;
positions must keep their stops and the app must recover by itself.

## 8. Switch to live

0. **Wipe the rehearsal data** so live starts clean (demo prices, fills, journal and
   logins are deleted; the app and settings files stay):
   `docker compose -f infra/docker-compose.yml --env-file .env --profile trading
   --profile control --profile tunnel down -v`. Re-create your login afterwards
   (`bash scripts/server.sh add-user vijay`).
1. On Delta India (production): create a **read** key and a **trade** key, **withdrawals
   never enabled**, both whitelisted to the VPS IP only.
2. In `.env`: `DELTA_ENV=production`, `DELTA_ALLOW_PRODUCTION=true`, the two live keys.
3. `bash scripts/server.sh up` (asks you to type LIVE). The app shows a red LIVE bar.
4. Risk page: check the live limits; start at minimum size (GO_LIVE_PLAN §4).
5. New TradingView webhook for live (its own URL and secret); never reuse the testnet one.

## 9. Everyday

- Update from the app: **Settings → Deployments** (below). Or on the server:
  `bash scripts/server.sh update` (shows the new commits, asks, then restarts,
  waits up to 5 minutes and says "All parts healthy" or names the parts that are not; `check` does only that).
- Status: `bash scripts/server.sh status`; logs: `bash scripts/server.sh logs execution`.

### Deploying from the app (Deploy button)

Pull-based: nothing connects in. A systemd timer on the server (`tradearena-deployer.timer`,
installed by `provision.sh`; re-run it once on an existing server) runs
`engine/scripts/deployer.py` as `tradearena` every 30 s. It fetches `origin/main` with the
read-only deploy key and shows the waiting commits in Settings → Deployments. Deploy asks
for a fresh passkey/TOTP check and typing DEPLOY; "Deploy only when flat" waits until no
position is open. The deployer fast-forwards, runs `docker compose up -d --build`, waits for
the API and all six agents to report healthy, and otherwise resets to the previous commit
and rebuilds it. Every step's output is in the deploy's **Log**; the result is an alert.
Roll back goes to an earlier commit the same way (database migrations are not undone).

- Optional CI state: put a fine-grained GitHub token (this repository only; Actions,
  Checks, Commit statuses and Contents: read) in `/etc/tradearena/deployer.env` as root
  (`GITHUB_TOKEN=...`). With it, only commits whose CI passed can be deployed.
- What it did: `bash scripts/server.sh deployer` (as root: `journalctl -u tradearena-deployer`).
- Pause it: `systemctl stop tradearena-deployer.timer` (as root).

### Jarvis deploy flow (code changes by asking Jarvis)

"Jarvis, add X" -> you send it to Claude Code -> CI tests it -> you merge and deploy, each from
the Jarvis screen, panel 13 (docs/JARVIS.md §11). One-time setup:

1. **Claude on GitHub:** install the Claude GitHub app on this repository
   (https://github.com/apps/claude), then in the repository's Settings -> Secrets and
   variables -> Actions add ONE secret (type it into GitHub's page yourself; never a chat):
   - `CLAUDE_CODE_OAUTH_TOKEN` to use your Claude Pro/Max plan: on the Mac run
     `claude setup-token`, sign in with the Claude account that has the plan (it does not
     have to match the GitHub or server email), and paste the token it prints into GitHub.
     Runs count against the plan's usage limits; no per-use bill.
   - or `ANTHROPIC_API_KEY` (console.anthropic.com), billed per use.
   This GitHub secret covers Claude Code on GitHub only. The app can use your plan too: see
   step 11 (CLAUDE_CODE_OAUTH_TOKEN in the server's .env).
2. **Token for the server:** GitHub -> Settings -> Developer settings -> Fine-grained tokens:
   only this repository; permissions Issues, Pull requests and Contents: Read and write;
   Actions, Checks and Commit statuses: Read. Put it in the server's `.env`:
   `JARVIS_GITHUB_TOKEN=...` and `JARVIS_GITHUB_REPO=vijayspaul87/delta-india-platform`, then
   deploy (or `bash scripts/server.sh update`). Only the API container gets it.
3. **CI before deploy** (recommended): the deployer's own read-only token in
   `/etc/tradearena/deployer.env` (above), so a merge deploys only after CI on main passes.

Panel 13 says "Not set up yet" until step 2 is done; Jarvis can still draft changes.

### Monitoring (Prometheus + Grafana)

1. As `tradearena`, add `GRAFANA_ADMIN_PASSWORD=<a long random password>` to `.env`
   (`openssl rand -base64 24`), then `bash scripts/server.sh up`. That starts the profile
   `monitoring`: Prometheus (30 days, max 4 GB), Grafana, node / Postgres / Redis exporters
   and `metrics` (agent heartbeats and trading state; it also forwards Prometheus alerts to
   your phone through the Alert agent).
2. From the Mac: `ssh -N -L 3000:127.0.0.1:3000 root@<VPS-IP>`, then http://localhost:3000
   (user `admin`). The **TradeArena** dashboard is the home page.
3. Alerts (`infra/monitoring/rules.yml`): agent down, mark prices stale, agent errors,
   disk > 80 %, memory / CPU, Postgres / Redis down, deployer silent. They arrive like other
   alerts (ntfy / Mattermost / push) and are in Settings → Alerts.
4. Later, with Cloudflare: add a public hostname (e.g. `grafana.tradearena.co.in`) on the
   tunnel pointing at `http://grafana:3000`, behind the same Access policy; set
   `GRAFANA_ROOT_URL=https://grafana.tradearena.co.in` and `GRAFANA_COOKIE_SECURE=true`.

### Mattermost (alerts in the phone app)

Self-hosted Team Edition in the shared Postgres (own database and user), reached only
through the tunnel. The phone app cannot pass Cloudflare Access, so `chat.<domain>` has **no
Access application**: Mattermost's own login protects it (turn on MFA, no open sign-up).

1. As `tradearena`, in `.env`: `MATTERMOST_DB_PASSWORD=` + the output of
   `openssl rand -hex 24`, and `MATTERMOST_SITE_URL=https://chat.tradearena.co.in`.
   `bash scripts/server.sh up` creates the database and starts Mattermost.
2. Cloudflare: tunnel → add a public hostname `chat` . `tradearena.co.in` → HTTP
   `mattermost:8065`. Do NOT add an Access application for it.
3. Right away (the first account becomes the admin) open https://chat.tradearena.co.in, create
   your account and a team (e.g. `tradearena`). Profile → Security → **Multi-factor
   authentication** → set it up. System Console → Authentication → MFA → enforce if offered.
4. Create a channel `alerts` → Integrations → Incoming Webhooks → Add → channel `alerts`.
   Copy the id at the end of the URL, then in `.env`:
   `MATTERMOST_WEBHOOK_URL=http://mattermost:8065/hooks/<id>` (internal address: alerts never
   leave the server) and blank `NTFY_TOPIC=` to stop ntfy. `bash scripts/server.sh up`.
5. Phone: Mattermost app → server `https://chat.tradearena.co.in` → sign in (+ MFA code).
   Notifications go through Mattermost's free test push service (no delivery guarantee);
   `MATTERMOST_PUSH_CONTENTS=generic` hides the text in the notification itself.
6. Test: Settings → Alerts → send a test alert. Backups include the `mattermost` database.
   Trade alerts carry a chart picture when `MATTERMOST_SITE_URL` is set: Mattermost fetches it from
   `http://api:8000/integrations/mattermost/chart/...` itself (its image proxy is on in the compose file).
7. `/trend` bot (BTC / ETH chart read in the channel): Mattermost → Integrations → Slash
   Commands → Add: trigger word `trend`, Request URL
   `http://api:8000/integrations/mattermost/command`, method POST, autocomplete on (hint
   `[btc|eth|help]`). Copy the **token** it shows into `.env` as `MATTERMOST_COMMAND_TOKEN=`,
   then `bash scripts/server.sh up`. In any channel: `/trend`, `/trend eth`. It reads the stored
   candles (15m, 1h, 4h, 1d: EMA 20/50, RSI, ATR, 24 h range, funding, major crypto news) and
   says long / short / wait by fixed rules. Read-only: it never places orders.
8. Orders from Mattermost (`/entry`, setups, Close): add two more slash commands with the
   same Request URL, trigger words `entry` (hint `[btc|eth]`) and `close` (hint `[btc|eth]`),
   and put all tokens in `.env` comma-separated: `MATTERMOST_COMMAND_TOKEN=tok1,tok2,tok3`.
   Set `MATTERMOST_TRADER=<your TradeArena username>` (its authenticator confirms orders)
   and, on the app's **Risk** page, **Default order size** per symbol (0 = Mattermost orders
   off; the app's ticket starts at it too). `bash scripts/server.sh up`.
   - The `setups` agent posts up to `SETUPS_PER_HOUR` (default 4) setups, long and short,
     only when the 1h and 4h trends agree, with **Place order** / **Skip** buttons.
   - Place order opens a dialog for your authenticator code; then a limit order at the
     setup's entry, with the Risk page's stop % and R:R as SL / TP, goes Risk -> Execution.
     If the dialog cannot open: `/entry confirm <id> <code>`.
   - The confirmation has a **Close** button; `/close btc` closes the BTC position
     (reduce-only market order, no code).
9. `/deploy`: add one more slash command with the same Request URL, trigger word `deploy`, and
   its token to `MATTERMOST_COMMAND_TOKEN`. It shows the server version and new commits;
   **Deploy latest** asks for your authenticator code and queues the deploy (needs the
   deployer timer from "Deploying from the app").
10. `/bot` (the trading bots): one more slash command, trigger `bot`, same Request URL; add
   its token to `MATTERMOST_COMMAND_TOKEN`. `/bot` shows which bots are on and their results;
   `/bot risk 5` sets the dollars risked per paper trade (raising it asks for the code).
   `/bot week` shows the weekly performance report now; it is also posted every Sunday at the
   daily summary's time (`ALERT_WEEKLY_REPORT_DAY`, empty = off).
11. `/ask` (AI analyst, read-only): either your Claude Pro/Max plan or an API key.
   - Plan (no per-use bill; counts against the plan's limits): on the Mac run
     `claude setup-token`, then as `tradearena` add the token to `.env` as
     `CLAUDE_CODE_OAUTH_TOKEN=...` (never paste it in chat). The analyst, the trade reviews,
     the market journal, screen commands and translations then run through `claude -p`
     (Claude Code, installed in the image; engine/common/claudecli.py), and so does Jarvis
     (its tools served to claude -p by engine/jarvis/mcpserver.py). The token lasts a year:
     make a new one before it runs out.
     Easiest, from the app (a phone is enough, no SSH): Settings -> Claude plan -> Connect
     Claude plan (passkey/TOTP check), open the sign-in link it shows, sign in, paste the code
     back. The deployer runs Claude Code's sign-in on the server and writes the token into
     `.env` itself, then restarts the AI services (about a minute). Do it again before the
     year is up (the tab and Jarvis's health check show the date).
     Or over SSH (e.g. Termius) run, as `tradearena`,
     `bash scripts/server.sh claude-token`. It runs the same sign-in in the server's image:
     open the link it prints in the phone's browser, sign in, paste the code back, then paste
     the token it prints (hidden); it is saved to `.env` and the AI services restart.
   - API key: create one at console.anthropic.com (billed per use) and add it as
     `ANTHROPIC_API_KEY=...`. With both, the plan is used and the key is the backup.
   Then `bash scripts/server.sh up`. One more
   slash command, trigger `ask`, same Request URL, autocomplete hint `<question>`; add its token
   to `MATTERMOST_COMMAND_TOKEN`. Ask anything: `/ask is my BTC long safe?`, `/ask eth setup?`,
   `/ask` alone for a market read. It sees prices, the 4h trend, 30m zones, your positions,
   orders, risk limits and running strategies; it cannot place or change orders. Only the API
   container and the `reviewer` container get the key. `AI_DAILY_LIMIT` (default 40 questions
   a day) caps the bill. The same key turns on the AI trade reviews (reviewer agent: every
   trade analysed at open and close, Journal -> Analysis, daily digest); `AI_REVIEW_DAILY_LIMIT`
   (default 60) caps those. `/ask trade <key> <question>` asks about one journal trade.
   It also writes the market journal (Journal -> Market): every 15 min per symbol the analyst
   answers the same questions and makes a call that is graded later. `AI_CHECKIN_MINUTES`
   (15), `AI_CHECKIN_DAILY_LIMIT` (200) and `AI_CHECKIN_MODEL` (Sonnet by default) control its bill;
   `AI_CHECKIN_ENABLED=false` turns it off.
   The same key runs **Jarvis** (`jarvis` container, docs/JARVIS.md): it wakes on events,
   reads, may pause a bot or turn the kill switch on, and answers on the Jarvis
   screen. `JARVIS_DAILY_USD` (default 3) caps its bill; `JARVIS_ENABLED=false` turns it off.
   It posts a morning plan (08:30 IST, `JARVIS_PLAN_UTC=03:00`) and an evening report (23:30
   IST, `JARVIS_REPORT_UTC=18:00`) to the alerts channel. Ask it from Mattermost with
   `/trend jarvis <question>`, or add one more slash command, trigger `jarvis`, same Request
   URL, hint `<question>`, and add its token to `MATTERMOST_COMMAND_TOKEN`; `/jarvis` alone
   shows its status. `bash scripts/server.sh jarvis-bench` checks it picks the right tools.
   It may tune paper books and hold a setup off by itself (each change has an Undo on the
   Jarvis screen); going live or more live risk comes to you as a card there to approve with
   your code. `bash scripts/server.sh jarvis-ideas` prints its build list; `bash scripts/server.sh jarvis-spend` shows today's whole AI bill: Jarvis's thoughts plus the market check-ins, trade reviews and analyst calls (table `ai_usage`).
   Jarvis gives a second opinion on every bot trade that opens and watches the charts every
   minute (gold moves, strong key levels, regime changes), posting its short verdict to
   Mattermost; `JARVIS_SETUP_REVIEW=false` / `JARVIS_WATCH=false` turn these off.
   Jarvis also keeps its own PAPER book (never real money): the Jarvis screen shows its record
   and how far it is from the live bar. `JARVIS_PAPER=false` turns it off;
   `JARVIS_PAPER_RISK_USD` (5) and `JARVIS_PAPER_MAX_DAY` (4) size and cap it.
   Voice on the Jarvis screen uses the browser's own speech (no key): it needs the site on
   HTTPS and microphone permission; on iPhone use Safari (the installed app may not listen).

### From the phone (Termius) and the `ta` command

`ta` runs the server commands as the tradearena user in the app folder, from root or
tradearena: `ta` alone shows a numbered menu (status, logs, strategies, report, deployer,
update, backup, host, kill); `ta status`, `ta logs api`, `ta host`, ... run one directly; any
other word goes to `scripts/server.sh`. Installed by `provision.sh`; on a server set up before
it, once as root after the next deploy:
`install -m 755 /opt/tradearena/delta-india-platform/infra/vps/ta.sh /usr/local/bin/ta`.

Termius on the phone (SSH keys only, so the phone needs its own key):
1. Termius -> Keychain -> + -> Generate Key (Ed25519, name it "phone"). Open it and copy the
   public key (one line starting `ssh-ed25519`). A public key is not a secret.
2. Add it to the server from the Mac (which can already log in):
   `ssh root@<VPS-IP> "cat >> ~/.ssh/authorized_keys"`, paste the line, Enter, Ctrl-D.
3. Termius -> Hosts -> + : address = the VPS IP, username `root`, key = "phone". Connect.
4. Termius -> Snippets -> + : one per command, e.g. "ta status", "ta logs api", "ta" (menu).
   In a session tap the snippet to run it.
5. If the phone cannot connect but the Mac can: the firewall allows SSH only from ADMIN_IP
   (provision.sh). Check with `sudo ufw status`; to allow any address (rate-limited, keys only):
   `sudo ufw delete allow from <ADMIN_IP> to any port 22 proto tcp && sudo ufw limit 22/tcp`.

### Market news

The `news` agent (starts with the API) reads public RSS feeds every 5 minutes and keeps the
headlines that may move BTC / ETH: crypto first, then forex / macro (Fed, dollar, rates) and
major world events. The Dashboard's **Market news** box shows the last 24 h (MAJOR ones
marked); major ones also go to the alerts (at most `NEWS_ALERTS_PER_HOUR`). Feeds: `.env`
`NEWS_FEEDS`. Scoring is a keyword list in `engine/agents/news/__init__.py`.

## 10. Incident

1. **Kill switch** (header button, or `bash scripts/server.sh kill`).
2. Revoke the Delta keys on Delta's website.
3. Rotate secrets (new Delta keys, `.env` passwords, tunnel token).
4. Snapshot the VPS in the provider panel for investigation before changing anything else.

## 11. New server after a loss (server gone, terminated, moving provider)

Everything comes back from the nightly backup (database, Mattermost and its settings, `.env`
with all keys and passwords). Keep these four in your password manager, they are the only
things not on the server: `RESTIC_REPOSITORY`, `RESTIC_PASSWORD`, `B2_ACCOUNT_ID`,
`B2_ACCOUNT_KEY` (from `/etc/tradearena/backup.env`). Prove now and then that the backup
restores, on the current server as root (changes nothing):

```bash
bash /opt/tradearena/delta-india-platform/infra/vps/recover.sh --check
```

Every Sunday 09:30 IST the server does this check by itself
(`tradearena-backup-check.timer`) and posts the result to Mattermost: green "Backup check OK"
(latest backup time, size, tables), orange when the latest backup is over 2 days old, red
"Backup check FAILED" with the step that failed. No message on a Sunday means the check did
not run: `systemctl status tradearena-backup-check` as root.

On the new VPS (Ubuntu 24.04, in India, your Mac's SSH key added when ordering), as root:

```bash
git clone https://github.com/vijayspaul87/delta-india-platform.git /root/ta-setup
```

```bash
ADMIN_IP=<your home IP> bash /root/ta-setup/infra/vps/recover.sh
```

It runs `provision.sh`, asks for the four values (hidden typing), restores `.env`, the
database (TimescaleDB pre/post restore) and Mattermost, starts everything with
`server.sh up` (asks LIVE on a live server) and prints what is left by hand: the new IP in
both Delta API keys' whitelist, the Cloudflare tunnel showing the new connector (shut the old
server down if it still runs), sign in and check positions, first backup. The tunnel token,
domain, logins, passkeys, authenticator and Mattermost phone app stay the same. Lost: data
after the backup used (nightly 02:30), Grafana's history, Mattermost file uploads. If the old
server is still reachable, run `bash scripts/server.sh backup` there first. An older backup:
`SNAPSHOT=<id>` (from `restic snapshots`).

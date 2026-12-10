# Phase 4 acceptance: control API and alerts

PLAN.md §12, Phase 4: full manual trading via the API on testnet; every action audited;
alerts arrive on your phone by severity; no open inbound ports.

None of these steps restart the market data agent (they use `--no-deps` on new services).
Keep the trading agents running for the order steps (`bash scripts/local.sh trading-up`).

## What runs

```
 browser / phone ──HTTPS──▶ Cloudflare Access ──▶ Tunnel (outbound only) ──▶ api :8000
 or http://localhost:8000                                                     (no Delta keys)
                                                                                  │ intents
                                                                                  ▼
                                              Risk agent ──▶ Execution agent ──▶ Delta demo
 alerts stream, outcomes, fills, positions ──▶ Alert agent ──▶ Mattermost / Web Push / ntfy
                                                     └──── every minute ──▶ Healthchecks.io
```

| Service | Secrets it receives | Job |
|---|---|---|
| api | none from Delta; DB + Redis only | login, sessions, step-up, order intents, views, WS stream |
| alerts | Mattermost webhook, ntfy topic, VAPID, Healthchecks | route alerts by severity, watch agent health |
| cloudflared | `TUNNEL_TOKEN` only | outbound tunnel to Cloudflare; no ports opened |

Alert routing (each severity also goes to the channels below it):

| Severity | Channels | Examples |
|---|---|---|
| info | Mattermost | fills |
| important | + Web Push + ntfy (high) | position opened/closed, risk reject, order failed, agent recovered, kill released |
| critical | + ntfy at urgent priority (long vibration; can break through Do Not Disturb) | kill switch, liquidation risk, forced liquidation fill, reconciliation mismatch, agent down, new-device login, dead-man failure |

## 1. Set up the alert channels (all values go into `.env`, never into chat)

1. **Mattermost**: you need a Mattermost server you can sign in to (yours or your team's;
   Mattermost is free to self-host). Create a channel, e.g. `trading-alerts`. Then
   *Main menu → Integrations → Incoming Webhooks → Add Incoming Webhook*, pick that channel,
   save, and copy the URL (`https://<server>/hooks/<id>`) into `MATTERMOST_WEBHOOK_URL`.
   If *Integrations* is missing, an admin enables it in *System Console → Integrations →
   Integration Management → Enable Incoming Webhooks*. Install the Mattermost phone app and
   turn on notifications for that channel. Treat the URL like a password: anyone with it can
   post into the channel. (A Slack incoming-webhook URL works here too.)
2. **ntfy** (free, no account): make a private topic name
   ```bash
   bash scripts/local.sh admin ntfy-topic
   ```
   and copy the printed `NTFY_TOPIC=...` line into `.env`. Install the **ntfy** app (iPhone or
   Android), tap **+**, enter that exact topic, server `ntfy.sh`. On Android, open the topic's
   settings and allow urgent messages to override Do Not Disturb; on iPhone, allow
   notifications (Time Sensitive) for ntfy. The topic name is the only protection on public
   ntfy.sh: never share or post it. Free ntfy.sh allows a few hundred messages a day, far more
   than these alerts send (fills go to Mattermost only).
3. **Healthchecks.io**: create a check with period 1 minute, grace 3 minutes; copy its ping URL
   into `HEALTHCHECKS_URL`. Under *Integrations*, add email (and Mattermost or the phone app) so it can reach you
   when this machine is down.
4. **Web Push keys**:
   ```bash
   bash scripts/local.sh admin vapid
   ```
   Copy the two printed lines into `.env` (`VAPID_PRIVATE_KEY`, `VAPID_PUBLIC_KEY`).

Any channel left empty is skipped (and shows as `skipped: not configured` in `alert_log`).

## 2. Start the control plane and create your login

```bash
git pull
bash scripts/local.sh control-up          # builds the image, starts api + alerts
bash scripts/local.sh add-user vijay      # prints a TOTP setup key ONCE
bash scripts/local.sh status              # alerts agent health appears at the end
```

Add the setup key to an authenticator app (Google Authenticator, 1Password, ...). Then open
**http://localhost:8000/ui in Chrome** (Safari may drop the session cookie on plain
`http://localhost`; the tunnel in step 6 is HTTPS and works in any browser).

- [ ] Sign in with username + 6-digit code. Mattermost/ntfy/Web Push get a *new device
      login* alert (critical) the first time.
- [ ] *Add a passkey on this device* (Touch ID). Sign out, then *Sign in with passkey*.
- [ ] *Enable alerts on this device*, allow notifications.
- [ ] *Send test alert* with info, then important, then critical: info arrives in Mattermost;
      important also in the ntfy app and as a browser notification; critical in the ntfy
      app at urgent priority (long vibration, stays on the lock screen).

## 3. Manual trading through the API

The examples use `curl` with a cookie file. Every change needs an `Origin` header matching
`API_ORIGIN` and a unique `Idempotency-Key` (the same key twice = the same single order).

```bash
J=/tmp/delta-cookies; O="Origin: http://localhost:8000"; T="Content-Type: application/json"
k() { echo "Idempotency-Key: $(uuidgen)"; }
curl -s -c $J -b $J -H "$O" -H "$T" -H "$(k)" -X POST localhost:8000/auth/login/totp \
  -d '{"username":"vijay","code":"123456"}'          # your current code
curl -s -b $J localhost:8000/positions
# a buy limit 2% below mark, so it rests instead of filling:
P=$(docker compose -f infra/docker-compose.yml --env-file .env exec -T postgres psql -U delta \
    -d delta -tAc "select round(price*0.98) from mark_prices where symbol='BTCUSD' order by ts desc limit 1")
curl -s -b $J -H "$O" -H "$T" -H "Idempotency-Key: accept-1" -X POST localhost:8000/orders \
  -d "{\"symbol\":\"BTCUSD\",\"side\":\"buy\",\"size\":1,\"limit_price\":\"$P\"}"
```

- [ ] Place (above) returns `"status": "done"` and the order shows on demo.delta.exchange;
      `result.id` is the exchange order id used below.
- [ ] Repeat the same command (same `Idempotency-Key: accept-1`): same `intent_id`,
      `"replayed": true`, still one order on the exchange.
- [ ] Modify: `PATCH /orders/<id>` with `{"symbol":"BTCUSD","limit_price":"<lower>"}`.
- [ ] Cancel: `DELETE /orders/<id>?symbol=BTCUSD`.
- [ ] Market buy 1 then `POST /positions/BTCUSD/close`: position opened / closed alerts
      (important) arrive.
- [ ] An order above 2000 USD notional (e.g. size 50) without a recent code answers
      `403 step_up_required`. `POST /auth/step-up` with `{"code":"<code>"}`, then it goes
      through (Risk may still reject it on limits, with a reason).
- [ ] `POST /leverage` and raising a risk limit (`PUT /risk-limits`) also need step-up;
      lowering a limit does not.
- [ ] Kill switch from the page (or `POST /kill-switch {"active":true}`): works **without**
      step-up; orders cancelled, positions closed, critical alert. Releasing it
      (`{"active":false}`) needs step-up.
- [ ] `GET /audit` lists every login, order action, kill and limit change with `user:vijay`.

## 4. Agent-down alert

```bash
bash scripts/local.sh trading-down     # stop risk, execution, reconciliation
```

- [ ] Within about 75 s: three critical *AGENT DOWN* alerts; Healthchecks.io shows the check
      as *down* (it got `/fail` pings). `bash scripts/local.sh trading-up` brings them back
      with *Agent recovered* alerts, and the check returns to *up*.

## 5. Server-dead alert

```bash
bash scripts/local.sh control-down     # stops the alert agent itself
```

- [ ] After period + grace (about 4 min) Healthchecks.io alerts you through its own
      integrations. Start again with `control-up`.

## 6. Remote access with zero inbound ports (Cloudflare Tunnel + Access)

Needs a Cloudflare account with a domain on it. In the Cloudflare dashboard:

1. *Zero Trust → Networks → Tunnels → Create a tunnel* (type *Cloudflared*), name it, copy the
   token into `.env` as `TUNNEL_TOKEN`.
2. In the tunnel, add a *Public hostname*, e.g. `trade.<your-domain>`, service
   `HTTP` → `api:8000`.
3. *Zero Trust → Access → Applications → Add → Self-hosted*, the same hostname, policy
   *Allow* where *Emails* = your email. Session duration 24 h or less.
4. In `.env`:
   ```
   API_ORIGIN=https://trade.<your-domain>
   API_RP_ID=trade.<your-domain>
   API_TRUST_CF_IP_HEADER=true
   ```
5. ```bash
   bash scripts/local.sh control-up
   bash scripts/local.sh tunnel-up
   ```

- [ ] On your phone, open `https://trade.<your-domain>/ui`: Cloudflare Access asks for your
      email first, then the app's own login. Passkeys are bound to the domain, so add one
      again here. On iPhone, *Share → Add to Home Screen*, open it from there, then
      *Enable alerts on this device* (iOS only allows Web Push for Home Screen apps).
- [ ] `docker compose -f infra/docker-compose.yml --env-file .env --profile control
      --profile tunnel ps` shows no published ports except `127.0.0.1:...`; your router has
      no port forwards. The only way in from outside is the tunnel.

Note: `http://localhost:8000/ui` stops working while `API_ORIGIN` points at the domain
(the API checks the Origin of every change). Put the localhost values back to use it again.

## Result

All boxes ticked = Phase 4 PASS. Send me what failed, with
`bash scripts/local.sh logs api` or `logs alerts`, otherwise just "phase 4 pass".

# Live P&L on the phone's lock screen

A small Android app (`android/`) that shows each open symbol and its P&L after fees, green or red, updated every second.
It is there only while a trade is open. It can read that P&L and nothing else: no orders, no balance, no settings.

After fees = profit at the mark price minus the fees of a market order in and out, with 18 % GST. It is an estimate: a limit
fill costs less, and funding is not in it.

## 1. Cloudflare: let the phone reach this one path (once)

Skip this if your domain has no Cloudflare Access login page in front of it. The Access login asks for your email, which the
app can't answer. In Cloudflare: *Zero Trust > Access > Applications > Add an application > Self-hosted*:

1. Name: `phone-pnl`. Domain: `tradearena.co.in`, **path** `inbound/phone`.
2. Policy: action **Bypass**, *Include* > *Everyone*. Save.
3. Leave your main application as it is.

Check in a private browser window: `https://tradearena.co.in/inbound/phone/pnl` must show `{"error":"unknown_phone"}`,
and `https://tradearena.co.in/app/` must still ask for your email. Without the phone's key the path tells nothing, and 20
wrong keys from one address block it for up to 10 minutes.

## 2. The phone

Open TradeArena on the phone, *Settings > Alerts > Live P&L app (Android)*:

1. **Get the app**, open the download, and allow Chrome to install apps when Android asks (it is not from the Play Store).
2. **Connect this phone** and confirm with your code or passkey.
3. **Open it and connect**, then *Connect*, and allow notifications.

In the app, *Battery settings*: choose "don't optimise" for TradeArena Live. On OnePlus / OPPO also allow *Auto launch* for it
in the phone's app settings, or the phone may stop it.

**Widget:** hold the home screen > Widgets > TradeArena Live. On the lock screen only if your phone allows widgets there.

Lost the phone? *Remove* next to its name in *Settings > Alerts* ends its access within seconds.

## How it works

- `GET /inbound/phone/pnl` with the phone's key: one line of JSON a second while something changes, else every 5 seconds.
- Connected only while the screen is on (battery). When you wake the phone it reconnects, which takes about a second.
- No update for 12 seconds: the number is taken away rather than shown old.

## Building it

`android/build.sh OUT.apk` (needs the Android SDK and a signing key, see the script); tests: `cd android/test && gradle test`.
The built app is `web/public/tradearena-live.apk`. The signing key is never in the repository. An update signed with another key
needs the old app removed first (and the phone connected again).

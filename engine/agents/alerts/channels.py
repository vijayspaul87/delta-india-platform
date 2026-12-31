"""Alert delivery channels. Each returns a short status string for alert_log:
"sent", "skipped: not configured", or "error: <reason>". Errors never include URLs or
tokens (a webhook URL is itself a secret)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

import asyncpg
import httpx

from engine.common import alertchart, alertroute, jsonx, signaltext
from engine.common.bus import RedisBus
from engine.common.config import Settings
from engine.common.mmformat import alert_message

log = logging.getLogger(__name__)

NOT_CONFIGURED = "skipped: not configured"
BTC_KINDS = ("econ.event", "btc.move", "signal.ob")
# own-risk ideas (near misses, trend reversals): their own channel when set
IDEA_KINDS = (
    "signal.near",
    "signal.reversal",
    "signal.retest",
    "signal.zone",
    "signal.failed",
    "signal.confluence",
    "signal.frvp",
    "signal.strong",  # conviction score: strong / medium trades for manual use (conviction.py)
    "signal.calm",  # a STRONG idea in a calm month while another STRONG runs
    "signal.again",  # a new entry into a running STRONG, for who missed it (secondchance.py)
    "signal.confirm",  # a STRONG that closed 7m candles agree with: a paper test (confirm.py)
    "signal.claude",  # Claude's BUY / SELL by the strategy of the week (marketjournal.py)
    "signal.result",  # how a call turned out: passed / failed and why
)


@dataclass(frozen=True)
class Alert:
    severity: str  # info | important | critical
    kind: str
    title: str
    body: str
    payload: dict[str, Any]


def _text(a: Alert) -> str:
    """The body for plain-text channels: first whether it suggests a trade at all, last Jarvis's
    view of the event when it has one."""
    view = str(a.payload.get("jarvis") or "")
    body = "\n".join(x for x in (signaltext.no_call(a.kind), a.body) if x)
    return f"{body}\n\nJarvis: {view}".strip() if view else body


def _err(e: Exception) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        return f"error: HTTP {e.response.status_code}"
    return f"error: {type(e).__name__}"


class Mattermost:
    """Mattermost incoming webhook (Integrations -> Incoming Webhooks). The URL itself is the
    secret. Colour-coded Slack-compatible attachments (engine/common/mmformat.py), so a Slack
    webhook URL works too. With `bus` a trade idea gets its picture (alertchart.py)."""

    def __init__(self, s: Settings, http: httpx.AsyncClient, bus: RedisBus | None = None) -> None:
        self.url, self.http = s.mattermost_webhook_url, http
        self.bus, self.api_url, self.site_url = bus, s.api_internal_url, s.mattermost_site_url
        self.btc_url = s.mattermost_btc_webhook_url
        self.ideas_url = s.mattermost_ideas_webhook_url
        self.ideas_channel = s.mattermost_ideas_channel.strip().lstrip("~")
        self.btc_channel = s.mattermost_btc_channel.strip().lstrip("~")

    async def send(self, a: Alert) -> str:
        # BTC / macro calendar alerts go to their own channel when one is set
        btc = a.kind in BTC_KINDS
        url = self.btc_url if self.btc_url and btc else self.url
        idea = a.kind in IDEA_KINDS
        if idea and self.ideas_url:
            url = self.ideas_url
        if not url:
            return NOT_CONFIGURED
        chart = await alertchart.link(self.bus, self.api_url, self.site_url, a.kind, a.payload)
        msg = alert_message(a.severity, a.kind, a.title, a.body, a.payload, chart)
        if btc and self.btc_channel and url == self.url:
            msg["channel"] = self.btc_channel
        if idea and self.ideas_channel:
            msg["channel"] = self.ideas_channel
        try:
            r = await self.http.post(url, json=msg)
            r.raise_for_status()
        except Exception as e:
            return _err(e)
        return "sent"


class Ntfy:
    """ntfy (ntfy.sh or self-hosted): free phone push. Important alerts at priority 4 (high),
    critical at 5 (urgent: long vibration, can break through Do Not Disturb). Published as
    JSON to the server root so titles may contain any characters. On public ntfy.sh anyone
    who knows the topic name can read it: use a long random topic
    (python -m api.admin ntfy-topic), or an access token on a reserved / self-hosted topic."""

    def __init__(self, s: Settings, http: httpx.AsyncClient) -> None:
        self.url = s.ntfy_url.rstrip("/")
        self.topic, self.token, self.http = s.ntfy_topic, s.ntfy_token, http

    async def send(self, a: Alert) -> str:
        if not (self.url and self.topic):
            return NOT_CONFIGURED
        critical = a.severity == "critical"
        msg = {
            "topic": self.topic,
            "title": a.title[:250],
            "message": (_text(a) or a.title)[:4000],
            "priority": 5 if critical else 4 if a.severity == "important" else 3,
            "tags": ["rotating_light"] if critical else ["warning"],
        }
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        try:
            r = await self.http.post(self.url, json=msg, headers=headers)
            r.raise_for_status()
        except Exception as e:
            return _err(e)
        return "sent"


class WebPush:
    """Web Push to every subscribed browser (VAPID). pywebpush is synchronous: run it in a
    thread. Subscriptions the push service reports gone (404/410) are deleted."""

    def __init__(self, s: Settings, pool: asyncpg.Pool) -> None:
        self.s, self.pool = s, pool

    async def send(self, a: Alert) -> str:
        if not (self.s.vapid_private_key and self.s.vapid_public_key):
            return NOT_CONFIGURED
        subs = await self.pool.fetch("SELECT endpoint, keys FROM push_subscriptions")
        if not subs:
            return "skipped: no subscriptions"
        payload = jsonx.dumps(
            {"title": a.title, "body": _text(a), "severity": a.severity, "kind": a.kind}
        ).decode()
        ok = 0
        errors: list[str] = []
        for sub in subs:
            keys = sub["keys"] if isinstance(sub["keys"], dict) else jsonx.loads(sub["keys"])
            info = {"endpoint": sub["endpoint"], "keys": keys}
            try:
                # a STRONG or PROBABLE buy or sell wakes a sleeping phone like a critical alert does
                urgency = "critical" if alertroute.best(a.kind, a.payload) else a.severity
                await asyncio.to_thread(self._push, info, payload, urgency)
                ok += 1
            except Exception as e:  # pywebpush.WebPushException carries .response
                status = getattr(getattr(e, "response", None), "status_code", None)
                if status in (404, 410):
                    await self.pool.execute(
                        "DELETE FROM push_subscriptions WHERE endpoint = $1", sub["endpoint"]
                    )
                    errors.append("gone")
                else:
                    msg = f"HTTP {status}" if status else type(e).__name__
                    errors.append(msg)
                    await self.pool.execute(
                        "UPDATE push_subscriptions SET last_error = $2 WHERE endpoint = $1",
                        sub["endpoint"],
                        msg,
                    )
        if ok and not errors:
            return "sent"
        return f"sent {ok}/{len(subs)}" + (f"; error: {', '.join(errors)}" if errors else "")

    async def send_pnl(self, endpoint: str, title: str, body: str, loud: bool = False) -> bool:
        """The lock-screen P&L (pnlticker.py) to one device: silent (`loud`: with the
        phone's sound, once, when the owner asked for it), dropped if not delivered within
        2 min. What became of it is kept for Settings > Alerts."""
        error: str | None = None
        if not (self.s.vapid_private_key and self.s.vapid_public_key):
            error = NOT_CONFIGURED
        else:
            raw = await self.pool.fetchval(
                "SELECT keys FROM push_subscriptions WHERE endpoint = $1", endpoint
            )
            if raw is None:
                return False
            keys = raw if isinstance(raw, dict) else jsonx.loads(raw)
            payload = jsonx.dumps(
                {"type": "pnl", "title": title, "body": body, "loud": loud}
            ).decode()
            try:
                await asyncio.to_thread(
                    self._push, {"endpoint": endpoint, "keys": keys}, payload, "pnl", 120
                )
            except Exception as e:
                status = getattr(getattr(e, "response", None), "status_code", None)
                if status in (404, 410):
                    await self.pool.execute(
                        "DELETE FROM push_subscriptions WHERE endpoint = $1", endpoint
                    )
                    return False
                error = f"HTTP {status}" if status else type(e).__name__
        await self.pool.execute(
            "UPDATE push_subscriptions SET pnl_error = $2,"
            " pnl_sent_at = CASE WHEN $2::text IS NULL THEN now() ELSE pnl_sent_at END"
            " WHERE endpoint = $1",
            endpoint,
            error,
        )
        return error is None

    def _push(self, info: dict[str, Any], payload: str, severity: str, ttl: int = 3600) -> None:
        from pywebpush import webpush

        urgency = {"critical": "high", "pnl": "high"}.get(severity, "normal")
        webpush(
            subscription_info=info,
            data=payload,
            vapid_private_key=self.s.vapid_private_key,
            vapid_claims={"sub": self.s.vapid_subject},
            ttl=ttl,
            headers={"Urgency": urgency},
        )


class Healthchecks:
    """External dead-man: if these pings stop, Healthchecks.io alerts on its own, even when
    this whole server is gone. A ping to <url>/fail reports a known problem now."""

    def __init__(self, s: Settings, http: httpx.AsyncClient) -> None:
        self.url, self.http = s.healthchecks_url.rstrip("/"), http

    async def ping(self, ok: bool, body: str = "") -> str:
        if not self.url:
            return NOT_CONFIGURED
        try:
            r = await self.http.post(self.url if ok else f"{self.url}/fail", content=body[:9000])
            r.raise_for_status()
        except Exception as e:
            return _err(e)
        return "sent"

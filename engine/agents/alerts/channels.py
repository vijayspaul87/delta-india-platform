"""Alert delivery channels. Each returns a short status string for alert_log:
"sent", "skipped: not configured", or "error: <reason>". Errors never include URLs or
tokens (the Telegram token is part of its URL path)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

import asyncpg
import httpx
import orjson

from engine.common.config import Settings

log = logging.getLogger(__name__)

TELEGRAM_API = "https://api.telegram.org"
PUSHOVER_API = "https://api.pushover.net/1/messages.json"
NOT_CONFIGURED = "skipped: not configured"


@dataclass(frozen=True)
class Alert:
    severity: str  # info | important | critical
    kind: str
    title: str
    body: str
    payload: dict[str, Any]


def _err(e: Exception) -> str:
    if isinstance(e, httpx.HTTPStatusError):
        return f"error: HTTP {e.response.status_code}"
    return f"error: {type(e).__name__}"


class Telegram:
    def __init__(self, s: Settings, http: httpx.AsyncClient) -> None:
        self.token, self.chat_id, self.http = s.telegram_bot_token, s.telegram_chat_id, http

    async def send(self, a: Alert) -> str:
        if not (self.token and self.chat_id):
            return NOT_CONFIGURED
        icon = {"critical": "[CRITICAL]", "important": "[!]"}.get(a.severity, "[i]")
        try:
            r = await self.http.post(
                f"{TELEGRAM_API}/bot{self.token}/sendMessage",
                json={
                    "chat_id": self.chat_id,
                    "text": f"{icon} {a.title}\n{a.body}"[:4000],
                    "disable_web_page_preview": True,
                },
            )
            r.raise_for_status()
        except Exception as e:
            return _err(e)
        return "sent"


class Pushover:
    """Critical alerts at emergency priority (2): repeats every 60 s until acknowledged,
    for up to an hour."""

    def __init__(self, s: Settings, http: httpx.AsyncClient) -> None:
        self.token, self.user, self.http = s.pushover_app_token, s.pushover_user_key, http

    async def send(self, a: Alert) -> str:
        if not (self.token and self.user):
            return NOT_CONFIGURED
        emergency = a.severity == "critical"
        data = {
            "token": self.token,
            "user": self.user,
            "title": a.title[:250],
            "message": (a.body or a.title)[:1024],
            "priority": "2" if emergency else "1",
        }
        if emergency:
            data |= {"retry": "60", "expire": "3600"}
        try:
            r = await self.http.post(PUSHOVER_API, data=data)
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
        payload = orjson.dumps(
            {"title": a.title, "body": a.body, "severity": a.severity, "kind": a.kind}
        ).decode()
        ok = 0
        errors: list[str] = []
        for sub in subs:
            keys = sub["keys"] if isinstance(sub["keys"], dict) else orjson.loads(sub["keys"])
            info = {"endpoint": sub["endpoint"], "keys": keys}
            try:
                await asyncio.to_thread(self._push, info, payload, a.severity)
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

    def _push(self, info: dict[str, Any], payload: str, severity: str) -> None:
        from pywebpush import webpush

        webpush(
            subscription_info=info,
            data=payload,
            vapid_private_key=self.s.vapid_private_key,
            vapid_claims={"sub": self.s.vapid_subject},
            ttl=3600,
            headers={"Urgency": "high" if severity == "critical" else "normal"},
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

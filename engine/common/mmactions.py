"""Signed Mattermost button contexts (Place order / Skip / Close).

Mattermost sends a button's context back unchanged when it is pressed. The context is signed
with an HMAC key that only TradeArena's containers know (random, kept in Redis), so a forged
or edited request to the action URL is refused. Contexts carry an expiry.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from engine.common.bus import RedisBus

KEY = "mm:action_key"


async def action_key(bus: RedisBus) -> bytes:
    """The shared signing key: created once (SET NX), then read by every container."""
    k = bus.prefix + KEY
    await bus.redis.set(k, secrets.token_hex(32), nx=True)
    raw = await bus.redis.get(k)
    return raw if isinstance(raw, bytes) else str(raw).encode()


def sign(key: bytes, data: dict[str, Any], ttl_s: int) -> str:
    body = base64.urlsafe_b64encode(
        json.dumps({**data, "exp": int(time.time()) + ttl_s}, separators=(",", ":")).encode()
    ).decode()
    mac = hmac.new(key, body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{mac}"


def verify(key: bytes, token: str, now: float | None = None) -> dict[str, Any] | None:
    """The signed data, or None when the signature is wrong or it has expired."""
    body, _, mac = str(token).rpartition(".")
    good = hmac.new(key, body.encode(), hashlib.sha256).hexdigest()
    if not body or not hmac.compare_digest(mac, good):
        return None
    try:
        data = json.loads(base64.urlsafe_b64decode(body.encode()))
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("exp", 0) < (now or time.time()):
        return None
    return data


def button(name: str, url: str, token: str, style: str = "default") -> dict[str, Any]:
    """A Mattermost interactive button whose context is the signed token."""
    return {
        "id": name.lower().replace(" ", ""),
        "name": name,
        "style": style,
        "integration": {"url": url, "context": {"t": token}},
    }

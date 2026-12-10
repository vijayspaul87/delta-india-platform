"""Delta Exchange request signing.

Source of truth used: official `delta-rest-client` v1.0.14 (functions generate_signature,
get_time_stamp, query_string, body_string). docs.delta.exchange was not reachable when this
was written; unit tests assert byte-for-byte equality with the official client's helpers.

    prehash   = METHOD + timestamp + path + query_string + body
    signature = hex(HMAC_SHA256(api_secret, prehash))
    timestamp = integer epoch SECONDS as a string
    query_string = "" or "?" + "&".join(k + "=" + quote_plus(str(v)))   (insertion order)
    body      = "" or json.dumps(body, separators=(",", ":"))
Headers: api-key, timestamp, signature.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import urllib.parse
from collections.abc import Mapping
from typing import Any


def query_string(query: Mapping[str, Any] | None) -> str:
    if not query:
        return ""
    return "?" + "&".join(f"{k}={urllib.parse.quote_plus(str(v))}" for k, v in query.items())


def body_string(body: Any | None) -> str:
    if body is None:
        return ""
    return json.dumps(body, separators=(",", ":"))


def timestamp_str(epoch_seconds: float) -> str:
    return str(int(epoch_seconds))


def sign(secret: str, method: str, timestamp: str, path: str, qs: str, body: str) -> str:
    prehash = method.upper() + timestamp + path + qs + body
    return hmac.new(secret.encode(), prehash.encode(), hashlib.sha256).hexdigest()


def auth_headers(
    api_key: str, api_secret: str, method: str, path: str, qs: str, body: str, epoch_seconds: float
) -> dict[str, str]:
    ts = timestamp_str(epoch_seconds)
    return {
        "api-key": api_key,
        "timestamp": ts,
        "signature": sign(api_secret, method, ts, path, qs, body),
    }

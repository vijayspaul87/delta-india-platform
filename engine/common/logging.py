"""Structured logging with secret masking (PLAN.md §8).

Masking happens in two layers, applied to the final rendered line so nothing slips through
via `extra` fields, exception text or repr() of objects:
1. Exact values registered at runtime (API keys/secrets as they are loaded).
2. Patterns: signature/api-key/timestamp-signed headers, bearer tokens, password fields.
"""

from __future__ import annotations

import logging
import re
import sys
import threading
from datetime import UTC, datetime
from typing import Any

from engine.common import jsonx

MASK = "***"

_registered: set[str] = set()
_lock = threading.Lock()

_PATTERNS: list[re.Pattern[str]] = [
    # bearer first, so "Authorization: Bearer <tok>" masks the token, not the word Bearer
    re.compile(r"(?i)(bearer\s+)([A-Za-z0-9._~+/=-]+)"),
    # header / kv forms:  api-key: X   "signature": "X"   api_secret=X   password=X
    re.compile(
        r"""(?ix)
        (["']?(?:api[-_]?key|api[-_]?secret|secret|signature|password|passwd|token|
               access[-_]?token|refresh[-_]?token|authorization)["']?
         \s*[:=]\s*["']?)
        (?!\*\*\*)([^"'\s,}&]+)
        """
    ),
]


def register_secret(value: str | None) -> None:
    """Register an exact secret value so it is masked wherever it appears in logs."""
    if value and len(value) >= 6:
        with _lock:
            _registered.add(value)


def mask(text: str) -> str:
    with _lock:
        values = sorted(_registered, key=len, reverse=True)
    for v in values:
        if v in text:
            text = text.replace(v, MASK)
    for pat in _PATTERNS:
        text = pat.sub(lambda m: m.group(1) + MASK, text)
    return text


_STD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for k, v in record.__dict__.items():
            if k not in _STD_ATTRS and not k.startswith("_"):
                payload[k] = v
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        line = jsonx.dumps(payload, default=str).decode()
        return mask(line)


class ConsoleFormatter(logging.Formatter):
    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(name)s: %(message)s")

    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        extras = {
            k: v
            for k, v in record.__dict__.items()
            if k not in _STD_ATTRS and not k.startswith("_")
        }
        if extras:
            base += " " + " ".join(f"{k}={v}" for k, v in extras.items())
        return mask(base)


def setup_logging(level: str = "INFO", fmt: str = "json") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter() if fmt == "json" else ConsoleFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level.upper())
    # httpx logs full URLs at INFO; keep it quiet.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)

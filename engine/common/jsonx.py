"""JSON for the whole platform: the standard library, with orjson's behaviour.

We used orjson until its 3.10.6-3.13.0 releases (all current ones) got four published memory-
safety advisories with no fixed release (PYSEC-2026-4403..4406: heap overflows in dumps, a
use-after-free and a key-hash collision in loads). This module keeps orjson's interface for
what we used, so callers only changed their import:

- dumps(obj, default=None) -> bytes: compact UTF-8; datetime / date / time as ISO 8601, UUID
  as text, dataclasses as objects, enums as their value; NaN / infinity become null (orjson
  did the same); anything else goes to `default` or raises TypeError.
- loads(bytes | bytearray | memoryview | str): rejects NaN / Infinity like orjson; every
  error, invalid UTF-8 included, is JSONDecodeError (a ValueError).
"""

from __future__ import annotations

import dataclasses
import enum
import json
import math
import uuid
from collections.abc import Callable
from datetime import date, datetime, time
from typing import Any

JSONDecodeError = json.JSONDecodeError
_SEP = (",", ":")


def _native(o: Any) -> Any:
    if isinstance(o, datetime | date | time):
        return o.isoformat()
    if isinstance(o, uuid.UUID):
        return str(o)
    if isinstance(o, enum.Enum):
        return o.value
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return {f.name: getattr(o, f.name) for f in dataclasses.fields(o)}
    raise TypeError(f"Type is not JSON serializable: {type(o).__name__}")


def _finite(o: Any) -> Any:
    """The same value with NaN / infinity replaced by None (orjson writes null)."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _finite(v) for k, v in o.items()}
    if isinstance(o, list | tuple):
        return [_finite(v) for v in o]
    return o


def dumps(obj: Any, default: Callable[[Any], Any] | None = None) -> bytes:
    def fallback(o: Any) -> Any:
        try:
            return _native(o)
        except TypeError:
            if default is None:
                raise
            return default(o)

    try:
        out = json.dumps(obj, separators=_SEP, ensure_ascii=False, allow_nan=False,
                         default=fallback)  # fmt: skip
    except ValueError:  # NaN / infinity somewhere: write them as null, like orjson
        out = json.dumps(_finite(_expand(obj, fallback)), separators=_SEP, ensure_ascii=False,
                         allow_nan=False, default=fallback)  # fmt: skip
    return out.encode()


def _expand(o: Any, fallback: Callable[[Any], Any]) -> Any:
    """Turn non-JSON values (datetimes, dataclasses...) into JSON ones, so _finite sees floats
    inside them too."""
    if isinstance(o, dict):
        return {k: _expand(v, fallback) for k, v in o.items()}
    if isinstance(o, list | tuple):
        return [_expand(v, fallback) for v in o]
    if o is None or isinstance(o, str | int | float | bool):
        return o
    return _expand(fallback(o), fallback)


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


def loads(data: bytes | bytearray | memoryview | str) -> Any:
    if isinstance(data, memoryview):
        data = data.tobytes()
    try:
        if isinstance(data, bytes | bytearray):
            data = data.decode("utf-8")
        return json.loads(data, parse_constant=_no_constant)
    except JSONDecodeError:
        raise
    except (UnicodeDecodeError, ValueError) as e:
        raise JSONDecodeError(str(e), data if isinstance(data, str) else "", 0) from None

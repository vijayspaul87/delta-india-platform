"""jsonx keeps orjson's behaviour for what the platform used (it replaced orjson)."""

import enum
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime

import pytest

from engine.common import jsonx


class Side(enum.Enum):
    BUY = "buy"


@dataclass
class P:
    a: int
    t: datetime


def test_dumps_like_orjson():
    t = datetime(2026, 12, 18, 9, 30, tzinfo=UTC)
    u = uuid.UUID(int=1)
    out = jsonx.dumps({"t": t, "d": date(2026, 1, 2), "u": u, "s": Side.BUY, "p": P(1, t),
                       "x": [1, 2.5, "é"]})  # fmt: skip
    assert isinstance(out, bytes)
    want = ('{"t":"2026-12-18T09:30:00+00:00","d":"2026-01-02",'
            '"u":"00000000-0000-0000-0000-000000000001","s":"buy",'
            '"p":{"a":1,"t":"2026-12-18T09:30:00+00:00"},"x":[1,2.5,"é"]}')  # fmt: skip
    assert out == want.encode()
    assert jsonx.dumps({"v": float("nan"), "w": [float("inf")], "p": P(1, t)}) == (
        b'{"v":null,"w":[null],"p":{"a":1,"t":"2026-12-18T09:30:00+00:00"}}')  # fmt: skip


def test_default_and_type_errors():
    class X:
        def __str__(self) -> str:
            return "x!"

    assert jsonx.dumps({"a": X()}, default=str) == b'{"a":"x!"}'
    with pytest.raises(TypeError):
        jsonx.dumps({"a": X()})


def test_loads_inputs_and_errors():
    assert jsonx.loads(b'{"a":1}') == {"a": 1}
    assert jsonx.loads('{"a":"\u00e9"}') == {"a": "é"}
    assert jsonx.loads(memoryview(b"[1,2]")) == [1, 2]
    assert jsonx.loads(bytearray(b"null")) is None
    for bad in (b"{", b"NaN", b'{"a":Infinity}', b"\xff\xfe"):
        with pytest.raises(jsonx.JSONDecodeError):
            jsonx.loads(bad)
    assert issubclass(jsonx.JSONDecodeError, ValueError)

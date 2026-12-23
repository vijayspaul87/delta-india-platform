"""Claude plan usage (engine/common/claudeusage.py): the windows read from Claude Code's
rate_limit_event whatever its shape, today's counts, a window past its reset reads 0 %, and the
line Jarvis's health check shows."""

import asyncio
import json
from typing import Any

from engine.common import claudecli, claudeusage


class FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, Any] = {}

    def pipeline(self, transaction: bool = False) -> "FakeRedis":
        return self

    def hincrby(self, k: str, f: str, n: int) -> None:
        h = self.kv.setdefault(k, {})
        h[f] = int(h.get(f, 0)) + n

    def hincrbyfloat(self, k: str, f: str, n: float) -> None:
        h = self.kv.setdefault(k, {})
        h[f] = float(h.get(f, 0)) + n

    def expire(self, k: str, s: int) -> None:
        pass

    def set(self, k: str, v: str, ex: int = 0) -> None:
        self.kv[k] = v

    async def execute(self) -> None:
        pass

    async def get(self, k: str) -> Any:
        return self.kv.get(k)

    async def hgetall(self, k: str) -> dict[str, Any]:
        return {f.encode(): str(v).encode() for f, v in self.kv.get(k, {}).items()}


def test_windows_in_any_shape() -> None:
    one = {"status": "allowed", "rateLimitType": "five_hour", "utilization": 0.23, "resetsAt": 9}
    assert claudeusage.windows(one) == [
        {"name": "5h", "used": 23.0, "resets_at": 9.0, "status": "allowed"}
    ]
    many = {
        "status": "allowed_warning",
        "windows": [
            {"rateLimitType": "five_hour", "utilization": 0.4, "resetsAt": 5},
            {"rateLimitType": "seven_day", "utilization": 0.81, "status": "allowed_warning"},
        ],
    }
    assert [(w["name"], w["used"]) for w in claudeusage.windows(many)] == [
        ("5h", 40.0),
        ("week", 81.0),
    ]
    keyed = {"five_hour": {"utilization": 0.1}, "seven_day_opus": {"utilization": 0.2}}
    assert [w["name"] for w in claudeusage.windows(keyed)] == ["5h", "week (Opus)"]
    assert claudeusage.windows({"status": "allowed"}) == []
    evs = [{"type": "system"}, {"type": "rate_limit_event", "rate_limit_info": one}]
    lim = claudeusage.from_stream(evs)
    assert lim and lim["windows"][0]["used"] == 23.0 and lim["status"] == "allowed"
    assert claudeusage.from_stream([{"type": "result"}]) is None


def test_record_and_read() -> None:
    r = FakeRedis()
    res = {"usage": {"input_tokens": 1000, "output_tokens": 200}, "total_cost_usd": 0.012}
    lim = {"windows": [{"name": "5h", "used": 23.0, "resets_at": 2e9, "status": "allowed"},
                       {"name": "week", "used": 41.0, "resets_at": 100.0, "status": "allowed"}],
           "seen_at": 1.0}  # fmt: skip
    asyncio.run(claudeusage.record(r, res, lim))
    asyncio.run(claudeusage.record(r, res, None))
    u = asyncio.run(claudeusage.read(r, now=1e9))
    assert u["today"] == {"calls": 2, "input": 2000, "output": 400, "cache_read": 0,
                          "api_usd": 0.02}  # fmt: skip
    # the week window reset at t=100: 0 % now; the 5h one is the busiest
    assert [(w["name"], w["used"]) for w in u["windows"]] == [("5h", 23.0), ("week", 0.0)]
    assert u["top"]["name"] == "5h"
    line = claudeusage.text(u)
    assert "5h 23% used" in line and "2 calls" in line and "~$0.02" in line
    assert json.loads(r.kv[claudeusage.LIMITS_KEY])["windows"][0]["name"] == "5h"


def test_stream_json_result_is_parsed() -> None:
    out = b"\n".join(
        json.dumps(e).encode()
        for e in [
            {"type": "system", "subtype": "init"},
            {"type": "rate_limit_event", "rate_limit_info": {"utilization": 0.5}},
            {
                "type": "result",
                "subtype": "success",
                "is_error": False,
                "result": "hi",
                "usage": {"input_tokens": 3, "output_tokens": 4},
            },
        ]
    )
    r = claudecli.parse(out, "m", False)
    assert r.content[0].text == "hi" and r.usage.output_tokens == 4
    # the old single-object form still reads
    one = json.dumps({"type": "result", "subtype": "success", "result": "x"}).encode()
    assert claudecli.parse(one, "m", False).content[0].text == "x"

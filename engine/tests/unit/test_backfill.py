import httpx
import respx

from engine.common.delta.client import DeltaClient
from engine.common.marketdata.backfill import MAX_PER_CALL, fetch_closed_candles

BASE = "https://x"


def responder(calls):
    def _r(request):
        p = request.url.params
        calls.append((p["symbol"], int(p["start"]), int(p["end"])))
        rows = [
            {"time": t, "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}
            for t in range(int(p["start"]), int(p["end"]) + 60, 60)
        ]  # end inclusive
        return httpx.Response(200, json={"success": True, "result": rows[::-1]})

    return _r


@respx.mock
async def test_chunks_and_excludes_open_candle():
    calls = []
    respx.get(url__startswith=f"{BASE}/v2/history/candles").mock(side_effect=responder(calls))
    now = 60 * 5000 + 30  # candle starting 60*5000 is still open
    async with DeltaClient(BASE) as c:
        rows = await fetch_closed_candles(c, "BTCUSD", "1m", 0, now, now_s=now)
    times = [r["time"] for r in rows]
    assert times == list(range(0, 60 * 5000, 60))  # oldest first, no dupes, no open candle
    assert len(calls) == -(-5000 // MAX_PER_CALL)
    assert all(e - s <= MAX_PER_CALL * 60 for _, s, e in calls)


@respx.mock
async def test_mark_symbol_prefix():
    calls = []
    respx.get(url__startswith=f"{BASE}/v2/history/candles").mock(side_effect=responder(calls))
    async with DeltaClient(BASE) as c:
        await fetch_closed_candles(c, "BTCUSD", "1h", 0, 7200, is_mark=True, now_s=10800)
    assert calls[0][0] == "MARK:BTCUSD"

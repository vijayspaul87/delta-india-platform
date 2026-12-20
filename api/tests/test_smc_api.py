"""GET /market/smc and the Jarvis smc tool: the chart's SMC layer from stored 1m candles."""

from datetime import UTC, datetime, timedelta

from engine.jarvis import tools as T
from engine.tests.unit.test_smc import _story


async def _store(pool, symbol: str, story, end: datetime) -> None:
    """Each 15m bar of the story as 15 one-minute candles (open, high, low, then the close),
    ending just before `end`, plus one forming 1m candle that must be ignored."""
    start = end - timedelta(minutes=15 * len(story) + 1)
    start = start.replace(second=0, microsecond=0)
    start -= timedelta(minutes=start.minute % 15)
    rows = []
    for i, (o, h, low, c) in enumerate(story):
        t0 = start + timedelta(minutes=15 * i)
        for k in range(15):
            px = [o, h, low][k] if k < 3 else c
            rows.append((symbol, "1m", t0 + timedelta(minutes=k), px, px if k != 1 else h,
                         px if k != 2 else low, px))  # fmt: skip
    rows.append((symbol, "1m", start + timedelta(minutes=15 * len(story)), 1, 1, 1, 1))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
        " source) VALUES ($1, $2, $3, $4, $5, $6, $7, 0, false, 't')",
        rows,
    )


async def test_smc_route_and_jarvis_tool(api):
    await api.create_user()
    await api.login()
    await _store(api.pool, "BTCUSD", _story(), datetime.now(UTC))
    r = await api.req("GET", "/market/smc?symbol=btcusd&minutes=15&days=2")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["symbol"] == "BTCUSD" and d["minutes"] == 15 and d["trend"] == "up"
    assert [s["side"] for s in d["signals"]] == ["buy"]
    assert d["signals"][0]["entry"] == 103.2 and d["price"] == 104.9  # the forming 1m ignored
    assert any(e["kind"] == "CHoCH" for e in d["events"])
    # bad input
    assert (await api.req("GET", "/market/smc?symbol=BTCUSD&minutes=500")).status_code == 422
    # no candles: an empty read, not an error
    e = (await api.req("GET", "/market/smc?symbol=XAUTUSD&minutes=15")).json()
    assert e["signals"] == [] and e["note"] == "not enough candles yet"
    # Jarvis reads the same
    c = T.Ctx(api.pool, None, None)
    tier, text, ok = await T.run_tool(c, "smc", {"symbol": "BTCUSD", "minutes": 15, "days": 2})
    assert ok and tier == "read"
    assert "structure up" in text and "latest signal BUY at 103.2" in text
    _, text, _ = await T.run_tool(c, "smc", {"symbol": "XAUTUSD"})
    assert "No smart money read" in text or "not enough" in text

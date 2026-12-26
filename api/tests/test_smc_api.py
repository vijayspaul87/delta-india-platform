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


async def test_smc_signal_with_its_backtest(api):
    """The chart and Jarvis see the newest backtest verdict beside the signal (nothing trades
    the signals by itself)."""
    from engine.common import jsonx

    await api.create_user()
    await api.login()
    pool = api.pool
    await _store(pool, "BTCUSD", _story(), datetime.now(UTC))
    d = (await api.req("GET", "/market/smc?symbol=BTCUSD&minutes=15&days=2")).json()
    assert d["record"] == {"minutes": 15, "tested": True, "lab": None}
    row = {"strategy": "smc_15m", "label": "x", "symbol": "BTCUSD", "trades": 2482,
           "avg_r": -0.398, "win_rate": 22.0, "pf": 0.48, "verdict": "losing"}  # fmt: skip
    nodata = {"strategy": "smc_60m", "label": "x", "symbol": "BTCUSD", "trades": 0,
              "avg_r": None, "win_rate": None, "pf": None, "verdict": "no data"}  # fmt: skip
    rid = await pool.fetchval(
        "INSERT INTO jarvis_backtests (created_by, source, days, symbols, status, rows,"
        " finished_at) VALUES ('t', 'delta', 730, '{BTCUSD}', 'done', $1::jsonb, now())"
        " RETURNING id",
        jsonx.dumps([row, nodata]).decode(),
    )
    rec = (await api.req("GET", "/market/smc?symbol=BTCUSD&minutes=15&days=2")).json()["record"]
    assert rec["lab"]["run"] == rid and rec["lab"]["verdict"] == "losing"
    assert rec["lab"]["trades"] == 2482
    five = (await api.req("GET", "/market/smc?symbol=BTCUSD&minutes=5&days=2")).json()["record"]
    assert five["tested"] is False and five["lab"] is None
    # Jarvis reads the same before it suggests a signal
    c = T.Ctx(pool, None, None)
    _, text, _ = await T.run_tool(c, "smc", {"symbol": "BTCUSD", "minutes": 15, "days": 2})
    assert f"Backtest (run #{rid}): 15m signals losing, -0.40R per trade" in text
    # a "no data" row of a run is not a result
    hour = (await api.req("GET", "/market/smc?symbol=BTCUSD&minutes=60&days=2")).json()["record"]
    assert hour["tested"] and hour["lab"] is None


def test_a_late_candle_is_waited_for():
    from engine.agents.setups import bar_seen

    assert bar_seen({"last_bar": 900}, 1800, 15, 1805)
    assert bar_seen({"last_bar": None}, 1800, 15, 1805)
    assert not bar_seen({"last_bar": 0}, 1800, 15, 1805)
    assert bar_seen({"last_bar": 0}, 1800, 15, 2101)  # long enough: no more waiting

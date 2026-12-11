"""Chart timeframes built from stored candles, and saving strategy settings from the chart."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from api.routes.market import base_resolution, bucket_start
from api.tests.test_phase5_api import BTC, add_products, n

DAY = datetime(2026, 12, 10, tzinfo=UTC)


async def add_candles(pool, resolution, start, count, step_min, *, mark=False):
    rows = []
    for i in range(count):
        ts = start + timedelta(minutes=i * step_min)
        p = Decimal(100 + i)
        rows.append(("BTCUSD", resolution, mark, ts, p, p + 2, p - 1, p + 1, Decimal(1), "ws"))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
        " source) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
        rows,
    )


@pytest.fixture
async def ready(api):
    await add_products(api.pool, BTC)
    await api.create_user()
    await api.login()
    return api


def test_base_resolution_and_buckets():
    stored = ["1m", "5m", "1h"]
    assert base_resolution("1m", stored) == "1m"
    assert base_resolution("7m", stored) == "1m"
    assert base_resolution("15m", stored) == "5m"
    assert base_resolution("4h", stored) == "1h"
    assert base_resolution("1d", stored) == "1h"
    assert base_resolution("7m", ["5m"]) is None
    assert base_resolution("6h", stored) is None  # not a chart timeframe
    # 7m bars restart at midnight UTC: the last bar of a day is 5 minutes long
    assert bucket_start(DAY + timedelta(minutes=1436), 7) == DAY + timedelta(minutes=1435)
    assert bucket_start(DAY + timedelta(days=1, minutes=3), 7) == DAY + timedelta(days=1)
    assert bucket_start(DAY + timedelta(hours=5, minutes=59), 240) == DAY + timedelta(hours=4)


async def test_app_config_lists_buildable_timeframes(ready):
    cfg = (await ready.c.get("/app-config")).json()
    assert cfg["resolutions"] == [
        "1m", "3m", "5m", "7m", "10m", "15m", "30m", "1h", "2h", "4h", "1d"
    ]  # fmt: skip
    assert cfg["stored_resolutions"] == ["1m", "5m", "1h"]


async def test_7m_bars_from_1m(ready):
    # 1m candles from 23:50 to 00:09 across midnight
    start = DAY - timedelta(minutes=10)
    await add_candles(ready.pool, "1m", start, 20, 1)
    bars = (await ready.c.get("/market/candles?symbol=BTCUSD&resolution=7m&limit=50")).json()
    times = [datetime.fromtimestamp(b["time"], UTC) for b in bars]
    # 23:48 (partial: data starts 23:50), 23:55 (5 min, day end), 00:00, 00:07
    assert times == [
        DAY - timedelta(minutes=12),
        DAY - timedelta(minutes=5),
        DAY,
        DAY + timedelta(minutes=7),
    ]
    first = bars[0]  # 1m candles i=0..4 (23:50..23:54)
    assert n(first["open"]) == 100 and n(first["close"]) == 105
    assert n(first["high"]) == 106 and n(first["low"]) == 99 and n(first["volume"]) == 5
    assert n(bars[2]["volume"]) == 7  # 00:00..00:06


async def test_limit_drops_a_cut_bar_and_before_pages(ready):
    await add_candles(ready.pool, "1m", DAY, 60, 1)
    bars = (await ready.c.get("/market/candles?symbol=BTCUSD&resolution=3m&limit=4")).json()
    # newest 4 bars, all complete (3 one-minute candles each)
    assert len(bars) == 4 and all(n(b["volume"]) == 3 for b in bars)
    assert bars[-1]["time"] == int((DAY + timedelta(minutes=57)).timestamp())
    older = (
        await ready.c.get(
            f"/market/candles?symbol=BTCUSD&resolution=3m&limit=4&before={bars[0]['time']}"
        )
    ).json()
    assert older[-1]["time"] == bars[0]["time"] - 180 and len(older) == 4


async def test_daily_from_hourly_and_stored_passthrough(ready):
    await add_candles(ready.pool, "1h", DAY - timedelta(days=1), 48, 60)
    await add_candles(ready.pool, "1m", DAY, 3, 1)
    days = (await ready.c.get("/market/candles?symbol=BTCUSD&resolution=1d")).json()
    assert [b["time"] for b in days] == [
        int((DAY - timedelta(days=1)).timestamp()),
        int(DAY.timestamp()),
    ]
    assert n(days[0]["open"]) == 100 and n(days[0]["close"]) == 124
    one = (await ready.c.get("/market/candles?symbol=BTCUSD&resolution=1m")).json()
    assert len(one) == 3
    bad = await ready.c.get("/market/candles?symbol=BTCUSD&resolution=6h")
    assert bad.status_code == 422 and "7m" in bad.json()["detail"]["detail"]


async def test_strategy_params_saved_free_while_research(ready):
    api = ready
    await api.expire_stepup()
    p = {"length": 400, "bayes_thr": 0.5, "use_adx_gate": True, "marker_mode": "Important only"}
    r = await api.req("PUT", "/strategies/vj_bayes_ob/params", json={"params": p})
    assert r.status_code == 200, r.text
    assert r.json()["params"] == p and r.json()["state"] == "research"
    got = (await api.c.get("/strategies/vj_bayes_ob/state")).json()
    assert got["params"]["length"] == 400
    # once it trades, changes need step-up
    await api.pool.execute("UPDATE strategies SET state = 'paper' WHERE name = 'vj_bayes_ob'")
    r = await api.req("PUT", "/strategies/vj_bayes_ob/params", json={"params": {"length": 300}})
    assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    await api.step_up()
    r = await api.req("PUT", "/strategies/vj_bayes_ob/params", json={"params": {"length": 300}})
    assert r.json()["params"] == {"length": 300}
    audits = await api.pool.fetch(
        "SELECT action FROM audit_log WHERE action = 'api.strategy_params' ORDER BY id"
    )
    assert len(audits) == 2
    bad = await api.req("PUT", "/strategies/Bad Name/params", json={"params": {}})
    assert bad.status_code == 422
    nested = await api.req("PUT", "/strategies/x/params", json={"params": {"a": {"b": 1}}})
    assert nested.status_code == 422


async def test_known_strategies_are_registered_without_a_runner(ready):
    rows = (await ready.c.get("/strategies")).json()
    by = {r["name"]: r for r in rows}
    assert by["vj_bayes_ob"]["state"] == "research" and by["mtf_trend"]["state"] == "backtested"
    assert "4h EMA 50/200" in by["mtf_trend"]["description"]
    assert not any(r["has_runner"] for r in rows)
    bands = by["ob_bands"]
    d = bands["schema"]["defaults"]
    assert (d["ltf_minutes"], d["trend_source"], d["setups"]) == (15, "ltf_bayes", ["ob_retest"])


async def test_mtf_settings_form_and_validation(ready):
    api = ready
    rows = (await api.c.get("/strategies")).json()
    mtf = next(r for r in rows if r["name"] == "mtf_trend")
    keys = [f["key"] for f in mtf["schema"]["fields"]]
    assert keys[:5] == ["symbol", "risk_pct", "max_contracts", "htf_minutes", "ltf_minutes"]
    sym = next(f for f in mtf["schema"]["fields"] if f["key"] == "symbol")
    assert set(sym["options"]) >= {"BTCUSD", "ETHUSD"}
    d = mtf["schema"]["defaults"]
    assert (d["symbol"], d["risk_pct"], d["htf_minutes"], d["ltf_minutes"]) == (
        "ETHUSD",
        0.5,
        240,
        7,
    )
    assert next(r for r in rows if r["name"] == "vj_bayes_ob")["schema"] is None

    async def put(params):
        return await api.req("PUT", "/strategies/mtf_trend/params", json={"params": params})

    ok = await put({"symbol": "BTCUSD", "risk_pct": 0.25, "htf_minutes": 60,
                    "setups": ["bos_retest", "pullback"]})  # fmt: skip
    assert ok.status_code == 200, ok.text
    assert ok.json()["params"]["setups"] == ["pullback", "bos_retest"]  # form order
    for bad, why in [
        ({"risk_pct": 5}, "between"),
        ({"symbol": "DOGEUSD"}, "one of"),
        ({"htf_minutes": 30}, "one of"),
        ({"setups": []}, "one or more"),
        ({"max_contracts": 1.5}, "whole number"),
        ({"surprise": 1}, "unknown setting"),
        ({"htf_ema_fast": 300, "htf_ema_slow": 200}, "shorter than slow"),
        ({"exit_on_htf_flip": "yes"}, "true or false"),
    ]:
        r = await put(bad)
        assert r.status_code == 422 and why in r.json()["detail"]["detail"], (bad, r.text)

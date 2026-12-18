"""Backtests from the Strategies page: run on stored candles in the background."""

import asyncio
import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from api.tests.test_phase5_api import BTC, ETH, add_products


async def add_1m(pool, symbol, minutes, *, mark=True, days_ago=0):
    end = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(days=days_ago)
    rows = []
    px = 50_000.0
    for i in range(minutes):
        ts = end - timedelta(minutes=minutes - i)
        o = px
        px = 50_000 + 1500 * math.sin(i / 400) + 300 * math.sin(i / 37)
        d = [Decimal(str(round(v, 1))) for v in (o, max(o, px) + 5, min(o, px) - 5, px)]
        rows.append((symbol, mark, ts, *d))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
        " source) VALUES ($1,'1m',$2,$3,$4,$5,$6,$7,1,'rest')",
        rows,
    )


@pytest.fixture
async def ready(api):
    await add_products(api.pool, BTC, ETH)
    await api.create_user()
    await api.login()
    await api.app.state.core.refresh_products()
    return api


async def wait_done(api, bt_id, timeout=30.0):
    for _ in range(int(timeout / 0.1)):
        r = (await api.c.get(f"/backtests/{bt_id}")).json()
        if r["status"] != "running":
            return r
        await asyncio.sleep(0.1)
    raise AssertionError("backtest did not finish")


FAST = {"htf_minutes": 60, "ltf_minutes": 3, "htf_ema_fast": 5, "htf_ema_slow": 10,
        "setups": ["pullback", "bos_retest"], "min_stop_pct": 0.1}  # fmt: skip


async def test_backtest_runs_on_stored_mark_candles(ready):
    api = ready
    await add_1m(api.pool, "BTCUSD", 3 * 1440)
    r = await api.req(
        "POST", "/backtests", json={"strategy": "mtf_trend", "days": 5, "params": FAST}
    )
    assert r.status_code == 202, r.text
    bt = await wait_done(api, r.json()["id"])
    assert bt["status"] == "done", bt["error"]
    res = bt["result"]
    assert res["config"]["symbol"] == "BTCUSD" and res["config"]["price"] == "mark"  # saved default
    assert res["config"]["params"]["ltf_minutes"] == 3 and res["config"]["bars"] > 1000
    assert set(bt["summary"]) == {"all", "in_sample", "out_of_sample"}
    assert isinstance(res["trades"], list) and isinstance(res["equity"], list)
    assert bt["params"]["htf_ema_slow"] == 10
    listed = (await api.c.get("/backtests")).json()
    assert listed[0]["id"] == bt["id"] and "result" not in listed[0]
    # audited, and no order intents created
    assert (
        await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'api.backtest'") == 1
    )
    assert await api.pool.fetchval("SELECT count(*) FROM order_intents") == 0


async def test_backtest_explains_missing_history_and_validates(ready):
    api = ready
    r = await api.req(
        "POST", "/backtests", json={"strategy": "ob_bands", "days": 30, "price": "traded"}
    )
    bt = await wait_done(api, r.json()["id"])
    assert bt["status"] == "failed" and "backfill" in bt["error"] and "traded" in bt["error"]
    bad = await api.req(
        "POST", "/backtests", json={"strategy": "mtf_trend", "params": {"risk_pct": 9}}
    )
    assert bad.status_code == 422 and "between" in bad.json()["detail"]["detail"]
    none = await api.req("POST", "/backtests", json={"strategy": "vj_bayes_ob"})
    assert none.status_code == 422
    assert (
        await api.req("POST", "/backtests", json={"strategy": "mtf_trend", "days": 999})
    ).status_code == 422


async def test_backtest_on_bybit_history(ready):
    api = ready
    await add_1m(api.pool, "BYBIT:BTCUSD", 2 * 1440, mark=False, days_ago=500)  # years back
    await add_1m(api.pool, "BTCUSD", 2 * 1440)  # Delta's own: not used
    r = await api.req(
        "POST",
        "/backtests",
        json={"strategy": "mtf_trend", "days": 730, "price": "bybit", "params": FAST},
    )
    assert r.status_code == 202, r.text
    bt = await wait_done(api, r.json()["id"])
    assert bt["status"] == "done", bt["error"]
    cfg = bt["result"]["config"]
    assert cfg["price"] == "bybit" and cfg["symbol"] == "BTCUSD"
    assert datetime.fromtimestamp(cfg["first_bar"], UTC) < datetime.now(UTC) - timedelta(days=400)
    # ETH has no Bybit history
    r = await api.req(
        "POST",
        "/backtests",
        json={"strategy": "mtf_trend", "symbol": "ETHUSD", "price": "bybit", "params": FAST},
    )
    bt = await wait_done(api, r.json()["id"])
    assert bt["status"] == "failed" and "no Bybit history for ETHUSD" in bt["error"]
    # more than a year only with Bybit history, at most three years
    for price, days in (("mark", 730), ("bybit", 1500)):
        r = await api.req(
            "POST", "/backtests", json={"strategy": "mtf_trend", "days": days, "price": price}
        )
        assert r.status_code == 422, (price, days)


async def test_bybit_missing_history_says_how_to_load(ready):
    api = ready
    r = await api.req("POST", "/backtests", json={"strategy": "mtf_trend", "price": "bybit"})
    bt = await wait_done(api, r.json()["id"])
    assert bt["status"] == "failed" and "bybit-load" in bt["error"]


async def test_one_run_at_a_time_and_private(ready):
    api = ready
    uid = await api.pool.fetchval("SELECT id FROM users")
    await api.pool.execute(
        "INSERT INTO backtests (id, user_id, strategy, request, params, status)"
        " VALUES (gen_random_uuid(), $1, 'mtf_trend', '{}', '{}', 'running')",
        uid,
    )
    r = await api.req("POST", "/backtests", json={"strategy": "mtf_trend"})
    assert r.status_code == 409
    bt_id = await api.pool.fetchval("SELECT id FROM backtests")
    await api.create_user("other")
    await api.login()
    assert (await api.c.get("/backtests")).json() == []
    assert (await api.c.get(f"/backtests/{bt_id}")).status_code == 404

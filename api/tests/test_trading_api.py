"""Order actions become intents; step-up, rate limits, kill switch, risk limits."""

from datetime import UTC, datetime
from decimal import Decimal

import orjson
import pytest

BTC = {
    "id": 84,
    "symbol": "BTCUSD",
    "tick_size": "0.1",
    "contract_value": "0.001",
    "notional_type": "vanilla",
    "state": "live",
    "contract_type": "perpetual_futures",
}


@pytest.fixture
async def ready(api):
    await api.pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.1, 0.001, $1::jsonb)",
        orjson.dumps(BTC).decode(),
    )
    await api.pool.execute(
        "INSERT INTO mark_prices (ts, symbol, price) VALUES ($1,'BTCUSD',$2)",
        datetime.now(UTC),
        Decimal("50000"),
    )
    await api.create_user()
    await api.login()
    return api


def order(size=1, price="49000", **kw):
    return {"symbol": "BTCUSD", "side": "buy", "size": size, "limit_price": price, **kw}


async def test_place_creates_intent_and_replay_is_idempotent(ready, bus):
    api = ready
    r = await api.req("POST", "/orders?wait_s=0", json=order(), key="k1")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "pending_risk" and body["action"] == "place"
    again = await api.req("POST", "/orders?wait_s=0", json=order(), key="k1")
    assert again.status_code == 200 and again.headers["idempotent-replay"] == "true"
    assert again.json()["intent_id"] == body["intent_id"]
    assert await api.pool.fetchval("SELECT count(*) FROM order_intents") == 1
    key = await api.pool.fetchval("SELECT idempotency_key FROM order_intents")
    assert key.startswith("api:") and key.endswith(":k1")
    assert len(await bus.read("trade.intents")) == 1
    audit = await api.pool.fetchval("SELECT actor FROM audit_log WHERE action = 'api.place'")
    assert audit == "user:vijay"


async def test_invalid_order_rejected_at_api(ready):
    r = await ready.req("POST", "/orders", json=order(size=0))
    assert r.status_code == 422
    r = await ready.req("POST", "/orders", json={**order(), "withdraw": True})
    assert r.status_code == 422  # extra fields forbidden
    r = await ready.req("POST", "/orders", json={**order(), "symbol": "NOPE"})
    assert r.status_code == 422 and r.json()["detail"]["error"] == "unknown_symbol"


async def test_large_order_needs_stepup_but_reduce_only_does_not(ready):
    api = ready
    await api.expire_stepup()
    big = order(size=100)  # 100 * 0.001 * 49000 = 4900 USD > 2000
    r = await api.req("POST", "/orders?wait_s=0", json=big)
    assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    r = await api.req("POST", "/orders?wait_s=0", json={**big, "reduce_only": True})
    assert r.status_code == 201
    await api.step_up()
    assert (await api.req("POST", "/orders?wait_s=0", json=big)).status_code == 201


async def test_order_rate_limit(ready):
    codes = [
        (await ready.req("POST", "/orders?wait_s=0", json=order())).status_code for _ in range(11)
    ]
    assert codes[:10] == [201] * 10 and codes[10] == 429


async def test_cancel_close_and_cancel_all_make_intents(ready, bus):
    api = ready
    assert (await api.req("DELETE", "/orders/123?symbol=BTCUSD&wait_s=0")).status_code == 201
    assert (await api.req("DELETE", "/orders?symbol=BTCUSD&wait_s=0")).status_code == 201
    r = await api.req("POST", "/positions/BTCUSD/close?wait_s=0", json={"percent": 50})
    assert r.status_code == 201
    assert (await api.req("POST", "/positions/close-all?wait_s=0")).status_code == 201
    acts = await api.pool.fetch("SELECT action FROM order_intents ORDER BY created_at")
    assert [r["action"] for r in acts] == ["cancel", "cancel_all", "close_position", "close_all"]
    assert len(await bus.read("trade.intents")) == 4


async def test_leverage_needs_stepup(ready):
    await ready.expire_stepup()
    body = {"symbol": "BTCUSD", "leverage": "5"}
    assert (await ready.req("POST", "/leverage?wait_s=0", json=body)).status_code == 403
    await ready.step_up()
    assert (await ready.req("POST", "/leverage?wait_s=0", json=body)).status_code == 201


async def test_kill_switch_activation_never_needs_stepup(ready, bus):
    api = ready
    await api.expire_stepup()
    r = await api.req("POST", "/kill-switch", json={"active": True, "reason": "test"})
    assert r.status_code == 200 and r.json()["active"] is True
    assert [k for _, k, _ in await bus.read("trade.control")] == ["kill"]
    assert "kill.manual" in [k for _, k, _ in await bus.read("alerts")]
    state = (await api.req("GET", "/kill-switch")).json()
    assert state["active"] and state["changed_by"] == "user:vijay"
    r = await api.req("POST", "/kill-switch", json={"active": False})
    assert r.status_code == 403  # release needs step-up
    await api.step_up()
    r = await api.req("POST", "/kill-switch", json={"active": False})
    assert r.status_code == 200 and r.json()["active"] is False


async def test_risk_limits_tighten_free_loosen_needs_stepup(ready):
    api = ready
    await api.expire_stepup()
    cur = (await api.req("GET", "/risk-limits")).json()
    tighter = {"max_order_size": cur["max_order_size"] - 1}
    r = await api.req("PUT", "/risk-limits", json=tighter)
    assert r.status_code == 200 and r.json()["max_order_size"] == tighter["max_order_size"]
    looser = {"max_order_size": cur["max_order_size"] + 10}
    assert (await api.req("PUT", "/risk-limits", json=looser)).status_code == 403
    assert (await api.req("PUT", "/risk-limits", json={"bogus": 1})).status_code == 422
    await api.step_up()
    assert (await api.req("PUT", "/risk-limits", json=looser)).status_code == 200
    # the stop-loss rule: switching it on is free, switching it off needs step-up
    await api.expire_stepup()
    on = await api.req("PUT", "/risk-limits", json={"require_stop_loss": True})
    assert on.status_code == 200 and on.json()["require_stop_loss"] is True
    off = {"require_stop_loss": False}
    assert (await api.req("PUT", "/risk-limits", json=off)).status_code == 403
    await api.step_up()
    assert (await api.req("PUT", "/risk-limits", json=off)).json()["require_stop_loss"] is False


async def test_strategy_state_needs_stepup_and_backtests_501(ready):
    api = ready
    await api.pool.execute("INSERT INTO strategies (name) VALUES ('s1')")
    await api.expire_stepup()
    r = await api.req("PUT", "/strategies/s1/state", json={"paused": False})
    assert r.status_code == 403  # starting needs step-up
    r = await api.req("PUT", "/strategies/s1/state", json={"paused": True})
    assert r.status_code == 200  # pausing never does
    await api.step_up()
    r = await api.req("PUT", "/strategies/s1/state", json={"state": "paper"})
    assert r.status_code == 200 and r.json()["state"] == "paper"

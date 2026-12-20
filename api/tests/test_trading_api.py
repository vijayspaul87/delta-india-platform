"""Order actions become intents; step-up, rate limits, kill switch, risk limits."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from engine.common import jsonx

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
        jsonx.dumps(BTC).decode(),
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


async def test_size_tiers_apply_edit_and_stepup(ready):
    """Risk page size tiers (500-5,000 contracts): one applied; its values become the global
    limits (and the correlated-group cap). Raising limits needs step-up; lowering does not."""
    api = ready
    j = (await api.req("GET", "/risk-profiles")).json()
    assert [t["contracts"] for t in j["tiers"]] == list(range(500, 5001, 500))
    assert j["active"] is None and j["matches"] is False
    assert j["usd_per_contract"] == 50  # no BTC price in this test: the fallback
    t500 = j["tiers"][0]["limits"]
    assert t500["max_order_size"] == 500 and t500["max_order_notional"] == 27000  # 25k x 1.05
    assert t500["max_total_exposure"] == 38000 and t500["max_daily_loss"] == 250
    assert t500["max_leverage"] == 100
    await api.expire_stepup()
    # larger than the testnet defaults (e.g. 100x): step-up first
    assert (await api.req("POST", "/risk-profiles/500/apply")).status_code == 403
    await api.step_up()
    r = await api.req("POST", "/risk-profiles/500/apply")
    assert r.status_code == 200 and r.json()["active"] == 500 and r.json()["matches"] is True
    lim = (await api.req("GET", "/risk-limits")).json()
    assert lim["max_order_size"] == 500 and float(lim["max_order_notional"]) == 27000
    groups = lim["correlation_groups"]
    assert groups and all(g["max_notional"] == 38000 for g in groups.values())
    # a bigger tier raises limits: step-up again
    await api.expire_stepup()
    assert (await api.req("POST", "/risk-profiles/1000/apply")).status_code == 403
    await api.step_up()
    assert (await api.req("POST", "/risk-profiles/1000/apply")).json()["active"] == 1000
    # editing the applied tier takes effect at once (lowering: no step-up)
    await api.expire_stepup()
    r = await api.req("PUT", "/risk-profiles/1000", json={"limits": {"max_daily_loss": 300}})
    assert r.status_code == 200 and r.json()["tiers"][1]["edited"] is True
    assert float((await api.req("GET", "/risk-limits")).json()["max_daily_loss"]) == 300
    # editing another tier only stores it
    r = await api.req("PUT", "/risk-profiles/5000", json={"limits": {"max_leverage": 50}})
    assert r.status_code == 200 and r.json()["tiers"][9]["limits"]["max_leverage"] == 50
    assert float((await api.req("GET", "/risk-limits")).json()["max_leverage"]) == 100
    # back down to 500: only lowers, so no step-up
    r = await api.req("POST", "/risk-profiles/500/apply")
    assert r.status_code == 200 and r.json()["active"] == 500
    assert (await api.req("GET", "/risk-limits")).json()["max_order_size"] == 500
    bad = {"limits": {"max_leverage": 5}}
    assert (await api.req("PUT", "/risk-profiles/700", json=bad)).status_code == 422
    bogus = {"limits": {"bogus": 1}}
    assert (await api.req("PUT", "/risk-profiles/1000", json=bogus)).status_code == 422
    # a limit changed by hand: the tier is still marked, but no longer matches
    await api.req("PUT", "/risk-limits", json={"max_open_orders": 3})
    j = (await api.req("GET", "/risk-profiles")).json()
    assert j["active"] == 500 and j["matches"] is False
    n = await api.pool.fetchval(
        "SELECT count(*) FROM audit_log WHERE action = 'risk_profile.apply'"
    )
    assert n >= 4


def test_correlated_group_changes_loosen_only_when_riskier():
    from api.routes.trading import _is_loosening

    old = {"crypto_majors": {"symbols": ["BTCUSD", "ETHUSD"], "max_notional": 5000}}
    lower = {"crypto_majors": {"symbols": ["ETHUSD", "BTCUSD"], "max_notional": 4000}}
    higher = {"crypto_majors": {"symbols": ["BTCUSD", "ETHUSD"], "max_notional": 9000}}
    fewer = {"crypto_majors": {"symbols": ["BTCUSD"], "max_notional": 4000}}
    added = {**old, "alts": {"symbols": ["SOLUSD"], "max_notional": 100}}
    assert _is_loosening("correlation_groups", old, lower) is False
    assert _is_loosening("correlation_groups", old, added) is False
    assert _is_loosening("correlation_groups", old, higher) is True
    assert _is_loosening("correlation_groups", old, fewer) is True
    assert _is_loosening("correlation_groups", old, {}) is True


def test_equity_limits_switching_on_or_off_needs_stepup():
    from api.routes.trading import _is_loosening

    assert _is_loosening("equity_notional_multiple", "0", 100) is True  # on: looser caps
    assert _is_loosening("equity_notional_multiple", "100", 50) is False  # lower M
    assert _is_loosening("equity_notional_multiple", "50", 100) is True
    assert _is_loosening("equity_notional_multiple", "50", 0) is True  # off: fixed caps again
    assert _is_loosening("daily_loss_pct", "5", 3) is False
    assert _is_loosening("daily_loss_pct", "5", 0) is True


async def test_trail_stop_box_on_an_order_and_the_switch_on_a_position(ready):
    api = ready
    # the box needs a stop-loss, on an order that opens / adds
    r = await api.req("POST", "/orders?wait_s=0", json=order(trail=True), key="t0")
    assert r.status_code == 422 and r.json()["detail"]["error"] == "trail_needs_stop"
    r = await api.req("POST", "/orders?wait_s=0",
                      json=order(trail=True, reduce_only=True, bracket_stop_loss_price="48000"),
                      key="t1")  # fmt: skip
    assert r.status_code == 422
    # with a stop: placed (the flag is not sent to Delta) and the wish remembered
    sl = order(trail=True, bracket_stop_loss_price="48500")
    r = await api.req("POST", "/orders?wait_s=0", json=sl, key="t2")
    assert r.status_code == 201 and r.json()["trail"] is True
    params = jsonx.loads(await api.pool.fetchval("SELECT params FROM order_intents"))
    assert "trail" not in params and params["bracket_stop_loss_price"] == "48500"
    w = await api.pool.fetchrow("SELECT * FROM trail_wanted")
    assert (w["symbol"], w["side"], w["seen_open"], w["set_by"]) == (
        "BTCUSD",
        1,
        False,
        "user:vijay",
    )
    # an order without the box changes nothing
    r = await api.req("POST", "/orders?wait_s=0", json=order(), key="t3")
    assert r.status_code == 201 and "trail" not in r.json()
    assert await api.pool.fetchval("SELECT count(*) FROM trail_wanted") == 1
    # the switch on an open position: shown in /positions, off and on again
    await api.pool.execute(
        "INSERT INTO positions (symbol, product_id, size, entry_price, raw)"
        " VALUES ('BTCUSD', 84, -500, 50000, '{}')"
    )
    (p,) = (await api.c.get("/positions")).json()
    assert p["trail"] is False  # the wish was for a long; this is a short
    r = await api.req("PUT", "/positions/btcusd/trail", json={"on": True})
    assert r.status_code == 200 and r.json() == {"symbol": "BTCUSD", "trail": True}
    (p,) = (await api.c.get("/positions")).json()
    assert p["trail"] is True
    assert await api.pool.fetchval("SELECT side FROM trail_wanted") == -1
    r = await api.req("PUT", "/positions/BTCUSD/trail", json={"on": False})
    assert (
        r.json()["trail"] is False
        and await api.pool.fetchval("SELECT count(*) FROM trail_wanted") == 0
    )
    r = await api.req("PUT", "/positions/ETHUSD/trail", json={"on": True})
    assert r.status_code == 409
    acts = [x["action"] for x in await api.pool.fetch("SELECT action FROM audit_log ORDER BY id")]
    assert acts.count("trail.on") == 2 and acts.count("trail.off") == 1


def test_your_trail_settings_loosen_only_when_later_or_wider():
    from api.routes.trading import _is_loosening

    assert _is_loosening("order_trail_be_r", "1", "0.5") is False  # break-even sooner
    assert _is_loosening("order_trail_be_r", "1", "0") is True  # no break-even step
    assert _is_loosening("order_trail_be_r", "0", "1") is False
    assert _is_loosening("order_trail_atr", "2", "3") is True
    assert _is_loosening("order_trail_after_r", "1.5", "1") is False

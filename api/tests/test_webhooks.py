"""TradingView webhooks: management (step-up, ownership) and the inbound receiver (IP, secret,
limits, dedupe), which only queues intents for Risk -> Execution."""

import pytest

from api.routes.webhooks import ip_allowed
from api.tests.test_phase5_api import BTC, ETH, add_products
from engine.common import jsonx

TV_IP = "52.89.214.238"


@pytest.fixture
async def ready(api):
    await add_products(api.pool, BTC, ETH)
    await api.create_user()
    await api.login()
    await api.app.state.core.refresh_products()
    return api


async def make_hook(api, **kw):
    await api.step_up()
    body = {"name": "tv-btc", "symbols": ["btcusd"], "max_size": 5, "cooldown_s": 0} | kw
    r = await api.req("POST", "/webhooks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def send(api, hook, msg=None, *, ip=TV_IP, raw=None, **kw):
    """Post like TradingView: no cookies, no Origin, no Idempotency-Key."""
    m = {"secret": hook["secret"], "symbol": "BTCUSD", "action": "buy", "size": 1} | (msg or {})
    path = hook["url"].removeprefix(api.settings.api_origin)
    content = raw if raw is not None else jsonx.dumps(m)
    api.c.cookies.clear() if kw.pop("no_cookies", False) else None
    return await api.c.post(
        path,
        content=content,
        headers={"content-type": "application/json", "cf-connecting-ip": ip},
    )


@pytest.fixture
async def hook(ready):
    ready.settings.api_trust_cf_ip_header = True  # behind the tunnel: CF-Connecting-IP
    return await make_hook(ready)


def test_ip_allowed():
    allowed = "52.89.214.238, 34.212.75.30,10.0.0.0/8"
    assert ip_allowed("52.89.214.238", allowed) and ip_allowed("10.1.2.3", allowed)
    assert not ip_allowed("1.2.3.4", allowed) and not ip_allowed("unknown", allowed)
    assert ip_allowed("1.2.3.4", "any")


async def test_create_needs_stepup_and_returns_secret_once(ready):
    await ready.expire_stepup()
    r = await ready.req(
        "POST", "/webhooks", json={"name": "a", "symbols": ["BTCUSD"], "max_size": 1}
    )
    assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    h = await make_hook(ready)
    assert h["symbols"] == ["BTCUSD"] and h["max_size"] == 5 and h["enabled"]
    assert h["url"] == f"{ready.settings.api_origin}/inbound/tradingview/{h['id']}"
    assert len(h["secret"]) >= 32 and h["message_example"]["secret"] == h["secret"]
    stored = await ready.pool.fetchval("SELECT secret_hash FROM webhooks")
    assert h["secret"] not in stored  # only the hash is kept
    listed = (await ready.c.get("/webhooks")).json()
    assert [w["name"] for w in listed["webhooks"]] == ["tv-btc"]
    assert "secret" not in listed["webhooks"][0] and "secret_hash" not in listed["webhooks"][0]
    # bad name, unknown symbol, duplicate name
    await ready.step_up()
    bad = {"name": "Bad Name!", "symbols": ["BTCUSD"], "max_size": 1}
    assert (await ready.req("POST", "/webhooks", json=bad)).status_code == 422
    unk = {"name": "x", "symbols": ["NOPE"], "max_size": 1}
    assert (await ready.req("POST", "/webhooks", json=unk)).status_code == 422
    dup = {"name": "tv-btc", "symbols": ["BTCUSD"], "max_size": 1}
    assert (await ready.req("POST", "/webhooks", json=dup)).status_code == 409
    acts = await ready.pool.fetch("SELECT action FROM audit_log WHERE action LIKE 'webhook.%'")
    assert [a["action"] for a in acts] == ["webhook.created"]


async def test_inbound_order_becomes_intent_without_session(hook, ready, bus):
    api = ready
    r = await send(api, hook, {"id": "L1-1700000000"}, no_cookies=True)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["accepted"] and not body["replayed"]
    row = await api.pool.fetchrow("SELECT * FROM order_intents")
    assert row["origin"] == "webhook:tv-btc" and row["action"] == "place"
    params = jsonx.loads(row["params"])
    assert params["side"] == "buy" and params["size"] == 1 and params["kind"] == "market"
    assert len(await bus.read("trade.intents")) == 1  # handed to Risk, nothing else
    # the same alert twice = one order
    again = await send(api, hook, {"id": "L1-1700000000"})
    assert again.status_code == 202 and again.json()["replayed"]
    assert again.json()["intent_id"] == body["intent_id"]
    assert await api.pool.fetchval("SELECT count(*) FROM order_intents") == 1
    # audited as the webhook; delivery log keeps the message without the secret
    assert (
        await api.pool.fetchval(
            "SELECT count(*) FROM audit_log"
            " WHERE actor = 'webhook:tv-btc' AND action = 'webhook.place'"
        )
        == 1
    )
    await api.login()
    dl = (await api.c.get(f"/webhooks/{hook['id']}/deliveries")).json()
    assert len(dl) == 2 and all(d["accepted"] for d in dl)
    assert dl[0]["payload"]["secret"] == "***" and dl[0]["intent_status"] == "pending_risk"
    assert dl[0]["reason"] == "replay"


async def test_inbound_actions_and_limit_orders(hook, ready):
    api = ready
    limit = {
        "action": "SELL",
        "type": "limit",
        "price": "51000",
        "id": "a",
        "stop_loss": "52000",
        "take_profit": "48000",
        "size": "2",
    }
    assert (await send(api, hook, limit)).status_code == 202
    close = {"action": "close", "percent": 50, "id": "b"}
    assert (await send(api, hook, close)).status_code == 202
    assert (await send(api, hook, {"action": "cancel", "id": "c"})).status_code == 202
    rows = await api.pool.fetch("SELECT action, params FROM order_intents ORDER BY created_at")
    assert [r["action"] for r in rows] == ["place", "close_position", "cancel_all"]
    p = jsonx.loads(rows[0]["params"])
    assert p["side"] == "sell" and p["kind"] == "limit" and p["limit_price"] == "51000"
    assert p["bracket_stop_loss_price"] == "52000" and p["size"] == 2
    assert jsonx.loads(rows[1]["params"])["percent"] == "50"


@pytest.mark.parametrize(
    ("msg", "status", "error"),
    [
        ({"symbol": "ETHUSD"}, 422, "symbol_not_allowed"),
        ({"size": 6}, 422, "size_above_max"),
        ({"size": "0.5"}, 422, "invalid_message"),
        ({"size": None}, 422, "invalid_message"),
        ({"type": "limit"}, 422, "invalid_message"),  # no price
        ({"qty": 1}, 422, "invalid_message"),  # unknown field
        ({"action": "hold"}, 422, "invalid_message"),
    ],
)
async def test_inbound_refusals_are_explained_and_alerted(hook, ready, bus, msg, status, error):
    r = await send(ready, hook, msg)
    assert r.status_code == status and r.json()["error"] == error, r.text
    assert "detail" in r.json()
    assert await ready.pool.fetchval("SELECT count(*) FROM order_intents") == 0
    d = await ready.pool.fetchrow("SELECT * FROM webhook_deliveries")
    assert not d["accepted"] and d["reason"].startswith(error)
    alerts = await bus.read("alerts")
    assert alerts and alerts[-1][1] == "webhook.refused"


async def test_inbound_auth(hook, ready, bus):
    api = ready
    # wrong IP: refused before anything else, no detail
    r = await send(api, hook, ip="1.2.3.4")
    assert r.status_code == 403 and r.json() == {"error": "forbidden"}
    # unknown id and wrong secret look the same to the sender
    other = hook | {"url": hook["url"][:-4] + "zzzz"}
    r1 = await send(api, other)
    r2 = await send(api, hook, {"secret": "wrong"})
    r3 = await send(api, hook, {"secret": 123})
    assert r1.status_code == r2.status_code == r3.status_code == 401
    assert r1.json() == r2.json() == {"error": "unauthorized"}
    # a wrong secret on a real webhook alerts the owner
    assert any(k == "webhook.refused" for _, k, _ in await bus.read("alerts"))
    # not JSON (TradingView sends text/plain then)
    r = await send(api, hook, raw=b"buy BTCUSD")
    assert r.status_code == 400 and r.json()["error"] == "not_json"
    r = await send(api, hook, raw=b"x" * 5000)
    assert r.status_code == 413
    assert await api.pool.fetchval("SELECT count(*) FROM order_intents") == 0
    # behind no proxy header trust, the CF header is ignored (the peer is not TradingView)
    api.settings.api_trust_cf_ip_header = False
    assert (await send(api, hook)).status_code == 403


async def test_disable_without_stepup_enable_and_rotate_with_it(hook, ready):
    api = ready
    await api.expire_stepup()
    r = await api.req("PATCH", f"/webhooks/{hook['id']}", json={"enabled": False})
    assert r.status_code == 200 and not r.json()["enabled"]
    assert (await send(api, hook, {"id": "x"})).status_code == 403
    await api.login()
    await api.expire_stepup()
    r = await api.req("PATCH", f"/webhooks/{hook['id']}", json={"enabled": True})
    assert r.status_code == 403
    r = await api.req("POST", f"/webhooks/{hook['id']}/rotate")
    assert r.status_code == 403
    await api.step_up()
    assert (await api.req("PATCH", f"/webhooks/{hook['id']}", json={"enabled": True})).is_success
    r = await api.req("PATCH", f"/webhooks/{hook['id']}", json={"symbols": ["BTCUSD", "ETHUSD"]})
    assert r.json()["symbols"] == ["BTCUSD", "ETHUSD"]
    new = (await api.req("POST", f"/webhooks/{hook['id']}/rotate")).json()
    assert new["secret"] != hook["secret"]
    assert (await send(api, hook, {"id": "y"})).status_code == 401  # old secret
    assert (await send(api, hook | {"secret": new["secret"]}, {"id": "y"})).status_code == 202
    await api.login()
    await api.expire_stepup()
    assert (await api.req("DELETE", f"/webhooks/{hook['id']}")).json() == {"deleted": True}
    assert (await send(api, new, {"id": "z"})).status_code == 401
    acts = [
        r["action"]
        for r in await api.pool.fetch(
            "SELECT action FROM audit_log WHERE action LIKE 'webhook.%' AND actor LIKE 'user:%'"
            " ORDER BY id"
        )
    ]
    assert acts == [
        "webhook.created",
        "webhook.changed",
        "webhook.changed",
        "webhook.changed",
        "webhook.secret_rotated",
        "webhook.deleted",
    ]


async def test_rate_limit_per_webhook(hook, ready):
    ready.settings.webhook_rate_per_min = 2
    codes = [(await send(ready, hook, {"id": str(i)})).status_code for i in range(3)]
    assert codes == [202, 202, 429]


async def test_other_users_webhooks_are_invisible(hook, ready):
    api = ready
    await api.create_user("other")
    await api.login()
    assert (await api.c.get("/webhooks")).json()["webhooks"] == []
    assert (await api.c.get(f"/webhooks/{hook['id']}/deliveries")).status_code == 404
    assert (await api.req("DELETE", f"/webhooks/{hook['id']}")).status_code == 404


async def test_management_needs_session_and_origin(hook, ready):
    api = ready
    r = await api.c.patch(f"/webhooks/{hook['id']}", json={"enabled": False})
    assert r.status_code == 400  # no Idempotency-Key
    api.c.cookies.clear()
    assert (await api.c.get("/webhooks")).status_code == 401


async def test_guards_stop_repeated_alerts_from_stacking_up(ready):
    """A test alert firing every minute used to buy again and again: the position cap counts
    the position, resting orders and orders still in flight; the cooldown spaces entries."""
    api = ready
    api.settings.api_trust_cf_ip_header = True
    hook = await make_hook(api, max_size=1, max_position=1, cooldown_s=0)
    first = await send(api, hook, {"id": "a"})
    assert first.status_code == 202
    # the first buy has not filled yet (no Risk agent here): it still counts
    again = await send(api, hook, {"id": "b"})
    assert again.status_code == 409 and again.json()["error"] == "position_limit"
    assert "now 1" in again.json()["detail"]
    # the same alert repeated is still a harmless replay, not a refusal
    assert (await send(api, hook, {"id": "a"})).json()["replayed"]
    # closes and reduce-only orders are never blocked
    assert (await send(api, hook, {"action": "close", "id": "c"})).status_code == 202
    ro = await send(api, hook, {"action": "sell", "reduce_only": True, "id": "d"})
    assert ro.status_code == 202
    # once filled, a long position of 1 still blocks another buy; a sell is allowed
    await api.pool.execute("UPDATE order_intents SET status = 'done'")
    await api.pool.execute(
        "INSERT INTO positions (symbol, product_id, size, raw) VALUES ('BTCUSD', 84, 1, '{}')"
    )
    assert (await send(api, hook, {"id": "e"})).json()["error"] == "position_limit"
    assert (await send(api, hook, {"action": "sell", "id": "f"})).status_code == 202
    assert await api.pool.fetchval("SELECT count(*) FROM order_intents WHERE action = 'place'") == 3


async def test_cooldown_between_entries(ready):
    api = ready
    api.settings.api_trust_cf_ip_header = True
    hook = await make_hook(api, name="tv-cool", max_size=5, max_position=10, cooldown_s=60)
    assert (await send(api, hook, {"id": "1"})).status_code == 202
    r = await send(api, hook, {"id": "2"})
    assert r.status_code == 409 and r.json()["error"] == "cooldown" and "60s" in r.json()["detail"]
    assert (await send(api, hook, {"action": "close", "id": "3"})).status_code == 202
    # changing the guard rails asks for step-up and is audited
    await api.expire_stepup()
    patch = await api.req("PATCH", f"/webhooks/{hook['id']}", json={"cooldown_s": 0})
    assert patch.status_code == 403
    await api.step_up()
    patch = await api.req(
        "PATCH", f"/webhooks/{hook['id']}", json={"cooldown_s": 0, "max_position": 3}
    )
    assert patch.json()["cooldown_s"] == 0 and patch.json()["max_position"] == 3


async def test_ping_is_authenticated_and_logged_but_trades_nothing(hook, ready):
    api = ready
    r = await send(api, hook, {"action": "ping", "id": "p1"})
    assert r.status_code == 202 and r.json() == {"accepted": True, "ping": True}
    assert await api.pool.fetchval("SELECT count(*) FROM order_intents") == 0
    d = await api.pool.fetchrow("SELECT * FROM webhook_deliveries")
    assert d["accepted"] and d["reason"].startswith("ping")
    assert (await send(api, hook, {"action": "ping", "secret": "wrong"})).status_code == 401
    bad = await send(api, hook, {"action": "ping", "symbol": "ETHUSD"})
    assert bad.status_code == 422 and bad.json()["error"] == "symbol_not_allowed"


async def set_position(api, size):
    await api.pool.execute("DELETE FROM positions")
    await api.pool.execute("UPDATE order_intents SET status = 'done'")  # nothing in flight
    if size:
        await api.pool.execute(
            "INSERT INTO positions (symbol, product_id, size, raw) VALUES ('BTCUSD', 84, $1, '{}')",
            size,
        )


async def intents(api):
    rows = await api.pool.fetch("SELECT action, params FROM order_intents ORDER BY created_at")
    out = []
    for r in rows:
        p = jsonx.loads(r["params"])
        out.append(r["action"] if r["action"] != "place" else f"{p['side']} {p['size']}")
    return out


async def test_target_actions_send_only_what_is_missing(ready):
    """For alertcondition() alerts (one per signal): the app works out the order from the
    position, so a repeated alert never stacks and a reversal closes first."""
    api = ready
    api.settings.api_trust_cf_ip_header = True
    hook = await make_hook(api, name="tv-target", max_size=2, max_position=2, cooldown_s=0)

    async def go(msg):
        r = await send(api, hook, msg)
        assert r.status_code == 202, r.text
        return r.json()

    assert (await go({"action": "long", "size": 1, "id": "1"}))["plan"] == "buy 1"
    # the same signal again (new id, the buy still in flight): nothing more
    assert (await go({"action": "long", "size": 1, "id": "2"}))["plan"].startswith("nothing to do")
    await set_position(api, 1)
    assert (await go({"action": "long", "size": 1, "id": "3"}))["plan"].startswith("nothing to do")
    assert (await go({"action": "long", "size": 2, "id": "4"}))["plan"] == "buy 1"  # top up
    await set_position(api, 2)
    # reversal: close the long, then sell
    assert (await go({"action": "short", "size": 1, "id": "5"}))["plan"] == "close then sell 1"
    await set_position(api, -1)
    assert (await go({"action": "exit_long", "id": "6"}))["plan"] == "nothing to do: not long"
    assert (await go({"action": "exit_short", "id": "7"}))["plan"] == "closing"
    # an exact repeat of a delivered alert is a replay
    assert (await go({"action": "exit_short", "id": "7"}))["replayed"]
    assert await intents(api) == ["buy 1", "buy 1", "close_position", "sell 1", "close_position"]
    # caps: the wanted position against max position; long/short need a size
    r = await send(api, hook, {"action": "long", "size": 3, "id": "8"})
    assert r.status_code == 409 and r.json()["error"] == "position_limit"
    r = await send(api, hook, {"action": "long", "size": None, "id": "9"})
    assert r.status_code == 422 and "size is required" in r.json()["detail"]


async def test_entries_get_stop_loss_and_take_profit_from_risk_defaults(ready):
    """Entries without their own SL/TP get them from the Risk page defaults (default stop %
    and risk:reward), priced from the latest mark; an alert's own stop sets the distance."""
    api = ready
    api.settings.api_trust_cf_ip_header = True
    hook = await make_hook(api, name="tv-brk", max_size=5, max_position=5, cooldown_s=0)
    await api.pool.execute(
        "INSERT INTO mark_prices (ts, symbol, price) VALUES (now(), 'BTCUSD', 50000)"
    )
    await api.step_up()
    r = await api.req("PUT", "/risk-limits", json={"default_stop_pct": "0.25", "reward_risk": "5"})
    assert r.status_code == 200, r.text

    r = await send(api, hook, {"action": "long", "size": 1, "id": "b1"})
    assert r.json()["plan"] == "buy 1 (SL 49875.0, TP 50625.0)"  # 0.25% stop, 1:5
    await set_position(api, 0)
    r = await send(api, hook, {"action": "sell", "size": 1, "stop_loss": "50100", "id": "b2"})
    assert r.status_code == 202, r.text
    p = jsonx.loads(
        await api.pool.fetchval(
            "SELECT params FROM order_intents WHERE params->>'side' = 'sell' ORDER BY created_at"
            " DESC LIMIT 1"
        )
    )
    assert (p["bracket_stop_loss_price"], p["bracket_take_profit_price"]) == ("50100", "49500.0")
    # switched off: entries go as sent
    await api.req("PUT", "/risk-limits", json={"auto_bracket_alerts": False})
    await set_position(api, 0)
    r = await send(api, hook, {"action": "short", "size": 1, "id": "b3"})
    assert r.json()["plan"] == "sell 1"

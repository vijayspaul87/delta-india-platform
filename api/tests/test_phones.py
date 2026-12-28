"""The live P&L phone app: pairing, its read-only key, and the feed after fees."""

from datetime import UTC, datetime
from decimal import Decimal as D

import pytest

from api.routes.phones import FAIL_LIMIT, FEED_PATH, feed, message
from api.tests.test_phase5_api import BTC, ETH, add_products
from engine.common import jsonx
from engine.common.trading.livepnl import live, net_pnl, open_rows


def test_net_pnl_takes_the_fees_of_both_sides_off():
    # 1000 lots x 0.001 BTC, +$100: fees (50,000 + 50,100) x 0.05 % x 1.18
    got = net_pnl(1000, D(50000), D(50100), D("0.001"), D("0.0005"))
    assert got == D(100) - D(100100) * D("0.00059")
    short = net_pnl(-1000, D(50000), D(50100), D("0.001"), D("0.0005"))
    assert short == D(-100) - D(100100) * D("0.00059")
    # inverse: worth less than its price move alone, and flat prices still cost the fees
    assert net_pnl(100, D(50000), D(50000), D(1), D("0.0005"), inverse=True) < 0


@pytest.fixture
async def ready(api):
    await add_products(api.pool, BTC, ETH)
    await api.create_user()
    await api.login()
    await api.pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, unrealized_pnl, raw)"
        " VALUES ('BTCUSD', 1000, 50000, 1, '{}')"
    )
    await api.pool.execute(
        "INSERT INTO mark_prices (ts, symbol, price) VALUES ($1, 'BTCUSD', 50100)",
        datetime.now(UTC),
    )
    return api


async def test_pairing_needs_a_step_up_and_the_key_opens_only_the_feed(ready):
    await ready.expire_stepup()
    assert (await ready.req("POST", "/phones", json={})).status_code == 403
    await ready.step_up()
    r = await ready.req("POST", "/phones", json={"name": "Pocket"})
    assert r.status_code == 201
    got = r.json()
    assert got["url"].endswith(FEED_PATH)
    kept = await ready.pool.fetchrow("SELECT * FROM phones")
    assert got["token"] not in str(dict(kept))  # only the hash
    listed = (await ready.c.get("/phones")).json()
    assert [p["name"] for p in listed] == ["Pocket"] and "token" not in str(listed)

    ready.c.cookies.clear()
    key = {"authorization": f"Bearer {got['token']}"}
    for path in ("/positions", "/phones", "/alerts"):
        assert (await ready.c.get(path, headers=key)).status_code == 401
    assert (await ready.c.get(FEED_PATH)).status_code == 401


async def test_wrong_keys_are_refused_and_then_blocked(ready):
    bad = {"authorization": "Bearer nope"}
    codes = [(await ready.c.get(FEED_PATH, headers=bad)).status_code for _ in range(FAIL_LIMIT + 1)]
    assert codes == [401] * FAIL_LIMIT + [429]


async def test_the_feed_follows_the_price_and_ends_when_the_phone_is_removed(ready, monkeypatch):
    monkeypatch.setattr("api.routes.phones.EVERY_S", 0.05)
    monkeypatch.setattr("api.routes.phones.CHECK_S", 0.0)
    st = ready.app.state.core
    await ready.step_up()
    phone = (await ready.req("POST", "/phones", json={})).json()

    async def gone():
        return False

    lines = feed(st, phone["id"], gone)
    first = jsonx.loads(await anext(lines))
    assert first["rows"][0]["n"] == "BTC" and first["total"] == first["rows"][0]["p"]
    assert first == message(await open_rows(st.pool), {}) and 0 < first["total"] < 100
    await st.bus.publish_json("md.mark_price", "mark_price", {"symbol": "BTCUSD", "price": "49000"})
    assert jsonx.loads(await anext(lines))["total"] < -1000
    await st.pool.execute("UPDATE positions SET size = 0")
    assert jsonx.loads(await anext(lines)) == {"rows": [], "total": 0}
    assert (await ready.req("DELETE", f"/phones/{phone['id']}")).json() == {"removed": True}
    with pytest.raises(StopAsyncIteration):
        await anext(lines)


async def test_a_position_without_a_price_shows_deltas_own_figure(ready):
    await ready.pool.execute("DELETE FROM mark_prices")
    assert live(await open_rows(ready.pool))[0].net == 1.0

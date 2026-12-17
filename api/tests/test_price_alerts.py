"""Price alerts API: add (known symbols only), list, delete; audited, no step-up."""

from api.tests.test_phase5_api import BTC, add_products


async def test_price_alerts_api(api):
    await add_products(api.pool, BTC)
    await api.create_user()
    await api.login()
    await api.expire_stepup()  # an alert places no order: no code needed
    r = await api.req(
        "POST", "/price-alerts", json={"symbol": "btcusd", "price": "46000", "note": "breakout"}
    )
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["symbol"] == "BTCUSD" and a["active"] is True and a["note"] == "breakout"
    bad = await api.req("POST", "/price-alerts", json={"symbol": "NOPE", "price": "1"})
    assert bad.status_code == 422
    assert (
        await api.req("POST", "/price-alerts", json={"symbol": "BTCUSD", "price": "0"})
    ).status_code == 422
    rows = (await api.req("GET", "/price-alerts?symbol=BTCUSD")).json()
    assert [x["id"] for x in rows] == [a["id"]]
    assert (await api.req("DELETE", f"/price-alerts/{a['id']}")).json() == {"deleted": a["id"]}
    assert (await api.req("GET", "/price-alerts")).json() == []
    assert (await api.req("DELETE", f"/price-alerts/{a['id']}")).status_code == 404
    acts = await api.pool.fetch(
        "SELECT action FROM audit_log WHERE action LIKE 'api.price_alert%' ORDER BY id"
    )
    assert [x["action"] for x in acts] == ["api.price_alert.add", "api.price_alert.delete"]

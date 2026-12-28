"""Read views, PnL, CSV export, agent health."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from engine.common.trading.state import add_fill, add_wallet_snapshot


async def seed_fills(pool):
    now = datetime.now(UTC)
    for i, (side, price) in enumerate([("buy", "50000"), ("sell", "51000")]):
        await add_fill(
            pool,
            {
                "fill_id": f"f{i}",
                "order_id": None,
                "symbol": "BTCUSD",
                "side": side,
                "size": 10,
                "price": price,
                "role": "taker",
                "ts": now - timedelta(minutes=5 - i),
            },
        )


async def test_reads_require_session_but_no_idempotency_key(api):
    await api.create_user()
    await api.login()
    for path in (
        "/positions",
        "/orders/open",
        "/orders/history",
        "/intents",
        "/fills",
        "/positions/closed",
        "/audit",
        "/health/agents",
        "/kill-switch",
        "/risk-limits",
        "/strategies",
    ):
        r = await api.c.get(path)
        assert r.status_code == 200, (path, r.text)


async def test_closed_positions_pnl_and_csv(api):
    await api.create_user()
    await api.login()
    await api.pool.execute(
        "INSERT INTO products (id, symbol, contract_value, raw) VALUES"
        " (84, 'BTCUSD', 0.001, '{\"notional_type\": \"vanilla\"}'::jsonb)"
    )
    await add_wallet_snapshot(api.pool, [{"asset_symbol": "USD", "balance": "1000"}])
    await seed_fills(api.pool)
    closed = (await api.c.get("/positions/closed")).json()
    assert len(closed) == 1 and Decimal(str(closed[0]["realized_pnl"])) == Decimal("10")
    pnl = (await api.c.get("/pnl?period=day")).json()
    assert pnl["closed_positions"] == 1 and pnl["wins"] == 1
    assert Decimal(str(pnl["realized_pnl_gross"])) == Decimal("10")
    assert (await api.c.get("/pnl?period=year")).status_code == 422

    r = await api.c.get("/export/trades.csv")
    assert r.headers["content-type"].startswith("text/csv")
    lines = r.text.strip().splitlines()
    assert lines[0].startswith("ts,symbol,side") and len(lines) == 3
    assert ",buy," in lines[1]  # oldest first
    assert (
        await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'api.export_trades'")
        == 1
    )


async def test_security_headers(api):
    r = await api.c.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert "max-age" in r.headers["strict-transport-security"]
    # the app's own pages may use the microphone (Jarvis voice), nothing else may
    assert r.headers["permissions-policy"] == "geolocation=(), camera=(), microphone=(self)"
    ui = await api.c.get("/app/")  # built or not
    assert "script-src 'self'" in ui.headers["content-security-policy"]


async def test_push_subscribe_and_test_alert(api, bus):
    await api.create_user()
    await api.login()
    assert (await api.c.get("/push/vapid-public-key")).status_code == 404
    api.app.state.core.settings = api.app.state.core.settings.model_copy(
        update={"vapid_public_key": "BPUB"}
    )
    assert (await api.c.get("/push/vapid-public-key")).json() == {"key": "BPUB"}
    sub = {
        "endpoint": "https://fcm.googleapis.com/fcm/send/abc",
        "keys": {"p256dh": "B" * 87, "auth": "a" * 22},
    }
    assert (await api.req("POST", "/push/subscribe", json=sub)).status_code == 200
    assert (await api.req("POST", "/push/subscribe", json=sub)).status_code == 200  # upsert
    assert await api.pool.fetchval("SELECT count(*) FROM push_subscriptions") == 1
    # P&L on this phone's lock screen: off until chosen, only for a subscribed device
    ep = sub["endpoint"]
    assert (await api.req("GET", f"/push/pnl-ticker?endpoint={ep}")).json()["mode"] == "off"
    r = await api.req("PUT", "/push/pnl-ticker", json={"endpoint": ep, "mode": "sign"})
    assert r.json() == {"mode": "sign"}
    await api.pool.execute("UPDATE push_subscriptions SET pnl_sent_at = now(), pnl_error = 'x'")
    st = (await api.req("GET", f"/push/pnl-ticker?endpoint={ep}")).json()
    assert st["mode"] == "sign" and st["sent_at"] and st["error"] == "x" and st["open"] is False
    await api.req("PUT", "/push/pnl-ticker", json={"endpoint": ep, "mode": "sign"})  # send it now
    st = (await api.req("GET", f"/push/pnl-ticker?endpoint={ep}")).json()
    assert st == {"mode": "sign", "sent_at": None, "error": None, "open": False}
    r = await api.req(
        "PUT",
        "/push/pnl-ticker",
        json={"endpoint": "https://push.example/other", "mode": "amounts"},
    )
    assert r.status_code == 404
    bad = {**sub, "endpoint": "http://insecure.example/x"}
    assert (await api.req("POST", "/push/subscribe", json=bad)).status_code == 422
    r = await api.req("DELETE", "/push/subscribe", json={"endpoint": sub["endpoint"]})
    assert r.json() == {"removed": True}
    r = await api.req("POST", "/push/test", json={"severity": "critical"})
    assert r.status_code == 200
    tests = [(k, d["severity"]) for _, k, d in await bus.read("alerts") if k == "test"]
    assert tests == [("test", "critical")]
    old = await api.c.get("/ui")  # the first login page is gone: its address opens the app
    assert old.status_code == 307 and old.headers["location"] == "/app/"

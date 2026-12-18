"""Phase 5 API additions: market views, order preview, devices/sessions/passkeys, alerts,
fill fees and slippage, and serving the web app."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from engine.common import jsonx
from engine.common.trading.state import add_fill, add_wallet_snapshot

BTC = {
    "id": 84,
    "symbol": "BTCUSD",
    "description": "Bitcoin perpetual",
    "tick_size": "0.5",
    "contract_value": "0.001",
    "notional_type": "vanilla",
    "state": "live",
    "contract_type": "perpetual_futures",
    "initial_margin": "1",  # percent
    "maintenance_margin": "0.5",  # percent
    "maker_commission_rate": "0.0002",  # fraction
    "taker_commission_rate": "0.0005",
    "default_leverage": "10",
    "position_size_limit": 100000,
    "settling_asset": {"symbol": "USD"},
    "quoting_asset": {"symbol": "USD"},
}
ETH = {**BTC, "id": 1699, "symbol": "ETHUSD", "contract_value": "0.01", "tick_size": "0.05"}
OPT = {**BTC, "id": 9, "symbol": "C-BTC-60000-311226", "contract_type": "call_options"}
DEAD = {**BTC, "id": 10, "symbol": "OLDUSD", "state": "expired"}
ZZZ = {**BTC, "id": 11, "symbol": "AAAUSD"}  # sorts first by name, but not streamed


async def add_products(pool, *prods):
    for p in prods:
        await pool.execute(
            "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value,"
            " raw) VALUES ($1,$2,$3,$4,$5,$6,$7::jsonb)",
            p["id"],
            p["symbol"],
            p["contract_type"],
            p["state"],
            Decimal(p["tick_size"]),
            Decimal(p["contract_value"]),
            jsonx.dumps(p).decode(),
        )


@pytest.fixture
async def ready(api):
    await add_products(api.pool, BTC, ETH, OPT, DEAD, ZZZ)
    now = datetime.now(UTC)
    await api.pool.execute(
        "INSERT INTO mark_prices (ts, symbol, price)"
        " VALUES ($1,'BTCUSD',45000), ($2,'BTCUSD',50000)",
        now - timedelta(hours=25),
        now,
    )
    await add_wallet_snapshot(api.pool, [{"asset_symbol": "USD", "balance": "100000"}])
    await api.create_user()
    await api.login()
    await api.app.state.core.refresh_products()
    return api


def n(v):
    """Money values are JSON strings (exact decimals)."""
    return None if v is None else float(v)


def order(size=1, price="49000", **kw):
    return {"symbol": "BTCUSD", "side": "buy", "size": size, "limit_price": price, **kw}


# ------------------------------------------------------------------ market


async def test_app_config(ready):
    cfg = (await ready.c.get("/app-config")).json()
    assert cfg["env"] == "testnet" and cfg["symbols"] == ["BTCUSD", "ETHUSD", "XAUTUSD"]
    assert cfg["stepup_order_notional"] == 2000.0 and cfg["web_push"] is False


async def test_products_units_filter_and_order(ready):
    r = await ready.c.get("/market/products")
    assert r.status_code == 200
    prods = r.json()
    # live futures only; streamed symbols (MD_SYMBOLS) first
    assert [p["symbol"] for p in prods] == ["BTCUSD", "ETHUSD", "AAAUSD"]
    btc = prods[0]
    assert btc["streamed"] and not prods[2]["streamed"]
    assert n(btc["initial_margin_pct"]) == 1.0 and n(btc["maintenance_margin_pct"]) == 0.5
    assert n(btc["max_leverage"]) == 100.0
    assert n(btc["taker_commission_rate"]) == 0.0005 and btc["settling_asset"] == "USD"
    opts = (await ready.c.get("/market/products?contract_types=call_options")).json()
    assert [p["symbol"] for p in opts] == ["C-BTC-60000-311226"]
    allp = (await ready.c.get("/market/products?include_inactive=true")).json()
    assert "OLDUSD" in {p["symbol"] for p in allp}


async def test_quote(ready):
    api = ready
    now = datetime.now(UTC)
    await api.pool.execute(
        "INSERT INTO ticks (ts, symbol, price, size, buyer_role)"
        " VALUES ($1,'BTCUSD',50010,3,'taker')",
        now,
    )
    await api.pool.execute(
        "INSERT INTO orderbook_snapshots (ts, symbol, seq, bids, asks) VALUES"
        ' ($1,\'BTCUSD\',1,\'[["49995","2"]]\'::jsonb,\'[["50005","1"]]\'::jsonb)',
        now,
    )
    await api.pool.execute(
        "INSERT INTO funding_rates (ts, symbol, rate) VALUES ($1,'BTCUSD',0.0001)", now
    )
    q = (await api.c.get("/market/quote/BTCUSD")).json()
    assert n(q["mark_price"]) == 50000 and n(q["last_price"]) == 50010
    assert n(q["best_bid"]) == 49995 and n(q["best_ask"]) == 50005
    # levels in any order: best = highest bid / lowest ask; a crossed book shows nothing
    await api.pool.execute(
        "INSERT INTO orderbook_snapshots (ts, symbol, seq, bids, asks) VALUES"
        ' ($1,\'BTCUSD\',2,\'[["49980","1"],["49996","2"]]\'::jsonb,'
        ' \'[["50020","1"],["50004","1"]]\'::jsonb)',
        now + timedelta(seconds=1),
    )
    q = (await api.c.get("/market/quote/BTCUSD")).json()
    assert n(q["best_bid"]) == 49996 and n(q["best_ask"]) == 50004
    await api.pool.execute(
        "INSERT INTO orderbook_snapshots (ts, symbol, seq, bids, asks) VALUES"
        ' ($1,\'BTCUSD\',3,\'[["51960","1"]]\'::jsonb,\'[["50004","1"]]\'::jsonb)',
        now + timedelta(seconds=2),
    )
    q = (await api.c.get("/market/quote/BTCUSD")).json()
    assert q["best_bid"] is None and q["best_ask"] is None
    await api.pool.execute("DELETE FROM orderbook_snapshots WHERE seq IN (2, 3)")
    assert n(q["funding_rate"]) == 0.0001
    assert n(q["change_24h_pct"]) == pytest.approx(11.111, rel=1e-3)
    assert n(q["leverage"]) == 10 and q["leverage_source"] == "product default"
    # a leverage change made through the platform wins over the default
    await api.pool.execute(
        "INSERT INTO order_intents (id, origin, action, symbol, params, status)"
        " VALUES (gen_random_uuid(), 'manual', 'set_leverage', 'BTCUSD',"
        " '{\"leverage\": \"5\"}'::jsonb, 'done')"
    )
    q = (await api.c.get("/market/quote/BTCUSD")).json()
    assert n(q["leverage"]) == 5 and q["leverage_source"] == "set here"
    # margin numbers for the ticket's auto-sizing
    assert q["settling_asset"] == "USD" and q["available_margin"] is None
    assert n(q["risk_max_leverage"]) == 10
    await api.pool.execute(
        "INSERT INTO wallet_snapshots (ts, asset, balance, available, equity, raw)"
        " VALUES (now(), 'USD', 120, 87.25, 120.5, '{}')"
    )
    q = (await api.c.get("/market/quote/BTCUSD")).json()
    assert n(q["available_margin"]) == 87.25 and n(q["equity"]) == 120.5
    assert (await api.c.get("/market/quote/NOPE")).status_code == 422


async def test_candles(ready):
    api = ready
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    for i in range(5):
        await api.pool.execute(
            "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
            " VALUES ('BTCUSD','1m',$1,$2,$3,$4,$5,10,'rest')",
            t0 + timedelta(minutes=i),
            *(Decimal(50000 + i + d) for d in (0, 5, -5, 1)),
        )
    c = (await api.c.get("/market/candles?symbol=BTCUSD&resolution=1m&limit=3")).json()
    assert [x["time"] for x in c] == [
        int((t0 + timedelta(minutes=i)).timestamp()) for i in (2, 3, 4)
    ]
    assert n(c[-1]["close"]) == 50005
    before = (t0 + timedelta(minutes=2)).isoformat().replace("+00:00", "Z")
    older = (await api.c.get(f"/market/candles?symbol=BTCUSD&before={before}")).json()
    assert len(older) == 2
    assert (await api.c.get("/market/candles?symbol=BTCUSD&mark=true")).json() == []
    assert (await api.c.get("/market/candles?symbol=BTCUSD&resolution=6h")).status_code == 422


# ------------------------------------------------------------------ preview


async def test_preview_estimates_and_risk_without_side_effects(ready):
    api = ready
    audits = await api.pool.fetchval("SELECT count(*) FROM audit_log")
    r = await api.req("POST", "/orders/preview", json=order(size=2))
    assert r.status_code == 200, r.text
    p = r.json()
    assert n(p["notional"]) == 98.0  # 2 * 0.001 * 49000
    assert n(p["leverage"]) == 10 and p["leverage_source"] == "product default"
    assert n(p["margin"]) == pytest.approx(9.8)
    assert n(p["fee_rate"]) == 0.0005 and n(p["fee"]) == pytest.approx(0.049)
    assert n(p["liquidation_price_approx"]) == pytest.approx(49000 * (1 - 0.1 + 0.005))
    assert n(p["max_leverage"]) == 100.0
    assert p["risk"]["approved"] is True and p["step_up_required"] is False
    # post-only pays maker; a short's liquidation price is above entry; leverage override
    p = (
        await api.req(
            "POST",
            "/orders/preview",
            json=order(side="sell", price="51000", post_only=True, leverage="20"),
        )
    ).json()
    assert n(p["fee_rate"]) == 0.0002 and p["fee_role"] == "maker"
    assert p["leverage_source"] == "requested"
    assert n(p["liquidation_price_approx"]) == pytest.approx(51000 * (1 + 0.05 - 0.005))
    # market order priced at the mark
    p = (
        await api.req(
            "POST",
            "/orders/preview",
            json={"symbol": "BTCUSD", "side": "buy", "size": 1, "kind": "market"},
        )
    ).json()
    assert n(p["price"]) == 50000 and p["price_source"] == "mark" and p["fee_role"] == "taker"
    # nothing created, sent or audited
    assert await api.pool.fetchval("SELECT count(*) FROM order_intents") == 0
    assert await api.pool.fetchval("SELECT count(*) FROM audit_log") == audits


async def test_preview_shows_failing_risk_checks_and_stepup(ready):
    api = ready
    p = (await api.req("POST", "/orders/preview", json=order(size=600))).json()
    assert p["risk"]["approved"] is False
    failed = {c["check"] for c in p["risk"]["checks"] if not c["ok"]}
    assert "max_order_size" in failed and "max_order_size" in p["risk"]["reason"]
    assert p["step_up_required"] is True  # 600 * 0.001 * 49000 = 29400 > 2000
    p = (await api.req("POST", "/orders/preview", json=order(size=1, price="30000"))).json()
    assert {c["check"] for c in p["risk"]["checks"] if not c["ok"]} == {"price_band.limit_price"}
    p = (await api.req("POST", "/orders/preview", json=order(size=600, reduce_only=True))).json()
    assert p["step_up_required"] is False and p["liquidation_price_approx"] is None


async def test_preview_validation(ready):
    api = ready
    r = await api.req("POST", "/orders/preview", json={**order(), "kind": "market"})
    assert r.status_code == 422  # market with a limit price
    r = await api.req("POST", "/orders/preview", json=order(), headers={"origin": "https://evil"})
    assert r.status_code == 403
    assert (
        await api.req("POST", "/orders/preview", json={**order(), "symbol": "X"})
    ).status_code == 422


# ------------------------------------------------------------------ devices, sessions, passkeys


async def test_devices_and_sessions_list_and_revoke(ready):
    api = ready
    devs = (await api.c.get("/auth/devices")).json()
    assert len(devs) == 1 and devs[0]["current"] and devs[0]["active_sessions"] == 1
    sess = (await api.c.get("/auth/sessions")).json()
    assert len(sess) == 1 and sess[0]["current"] and len(sess[0]["id"]) == 16
    # a second device logs in (fresh cookie jar)
    sid1, did1 = api.c.cookies.get("sid"), api.c.cookies.get("did")
    api.c.cookies.clear()
    await api.login()
    sid2 = api.c.cookies.get("sid")
    devs = (await api.c.get("/auth/devices")).json()
    other = next(d for d in devs if not d["current"])
    sess = (await api.c.get("/auth/sessions")).json()
    assert len(sess) == 2
    # revoke the first device: its session dies and its cookie cannot log in again
    r = await api.req("DELETE", f"/auth/devices/{other['id']}")
    assert r.status_code == 200 and r.json() == {"revoked": True, "current": False}
    assert (await api.c.get("/auth/me")).status_code == 200
    api.c.cookies.clear()
    api.c.cookies.set("sid", sid1)
    assert (await api.c.get("/auth/me")).status_code == 401
    api.c.cookies.set("did", did1)
    r = await api.req(
        "POST", "/auth/login/totp", json={"username": "vijay", "code": await api.code()}
    )
    assert r.status_code == 403 and "revoked" in r.json()["detail"]["detail"]
    # back on device 2: revoke its own session by id
    api.c.cookies.clear()
    api.c.cookies.set("sid", sid2)
    mine = next(s for s in (await api.c.get("/auth/sessions")).json() if s["current"])
    assert (await api.req("DELETE", "/auth/sessions/0000000000000000")).status_code == 404
    r = await api.req("DELETE", f"/auth/sessions/{mine['id']}")
    assert r.json() == {"revoked": True, "current": True}
    assert (await api.c.get("/auth/me")).status_code == 401
    actions = {r["action"] for r in await api.pool.fetch("SELECT action FROM audit_log")}
    assert {"auth.device_revoked", "auth.session_revoked"} <= actions


async def test_other_users_devices_are_out_of_reach(ready):
    api = ready
    from api.auth import AuthStore

    other, _ = await AuthStore(api.pool, api.settings).create_user("someone")
    dev = await api.pool.fetchval(
        "INSERT INTO devices (user_id, fingerprint) VALUES ($1, 'x') RETURNING id", other.id
    )
    assert (await api.req("DELETE", f"/auth/devices/{dev}")).status_code == 404
    assert not await api.pool.fetchval("SELECT revoked FROM devices WHERE id = $1", dev)


async def test_delete_passkey_needs_stepup(ready, bus):
    api = ready
    uid = await api.pool.fetchval("SELECT id FROM users WHERE username = 'vijay'")
    await api.pool.execute(
        "INSERT INTO webauthn_credentials (credential_id, user_id, public_key, name)"
        " VALUES ('cred1', $1, '\\x00', 'phone')",
        uid,
    )
    await api.expire_stepup()
    assert (await api.req("DELETE", "/auth/passkeys/cred1")).status_code == 403
    await api.step_up()
    assert (await api.req("DELETE", "/auth/passkeys/nope")).status_code == 404
    assert (await api.req("DELETE", "/auth/passkeys/cred1")).json() == {"removed": True}
    assert (await api.c.get("/auth/passkeys")).json() == []
    assert "auth.passkey_removed" in [k for _, k, _ in await bus.read("alerts")]


# ------------------------------------------------------------------ alerts, fills


async def test_alert_history(ready):
    api = ready
    for sev in ("info", "critical"):
        await api.pool.execute(
            "INSERT INTO alert_log (severity, kind, title, channels) VALUES ($1,'test','t',"
            ' \'{"ntfy": "sent"}\'::jsonb)',
            sev,
        )
    allr = (await api.c.get("/alerts")).json()
    assert [a["severity"] for a in allr] == ["critical", "info"]
    assert allr[0]["channels"] == {"ntfy": "sent"}
    assert len((await api.c.get("/alerts?severity=info")).json()) == 1
    assert (await api.c.get("/alerts?severity=bogus")).status_code == 422


async def test_fills_fee_estimate_and_slippage(ready):
    api = ready
    now = datetime.now(UTC)
    await add_fill(
        api.pool,
        {"fill_id": "a", "symbol": "BTCUSD", "side": "buy", "size": 10, "price": "50100",
         "role": "taker", "ts": now},
    )  # fmt: skip
    await add_fill(
        api.pool,
        {"fill_id": "b", "symbol": "BTCUSD", "side": "sell", "size": 10, "price": "50050",
         "role": "maker", "ts": now + timedelta(seconds=1)},
    )  # fmt: skip
    rows = {f["fill_id"]: f for f in (await api.c.get("/fills")).json()}
    assert n(rows["a"]["fee_est"]) == pytest.approx(10 * 0.001 * 50100 * 0.0005)
    assert n(rows["b"]["fee_est"]) == pytest.approx(10 * 0.001 * 50050 * 0.0002)
    assert n(rows["a"]["slippage"]) == 100  # bought 100 above the 50000 mark
    assert n(rows["b"]["slippage"]) == -50  # sold 50 above the mark: better than mark
    assert rows["a"]["origin"] == "external"
    assert len((await api.c.get("/fills?origin=manual")).json()) == 0
    csv = (await api.c.get("/export/trades.csv")).text
    assert csv.splitlines()[0].endswith("fee_est,slippage")
    closed = (await api.c.get("/positions/closed?symbol=BTCUSD")).json()
    assert len(closed) == 1 and closed[0]["funding"] is None
    assert (await api.c.get("/positions/closed?symbol=ETHUSD")).json() == []


# ------------------------------------------------------------------ web app


@pytest.fixture
def dist(tmp_path, api):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>app</title>")
    (tmp_path / "assets" / "index-abc123.js").write_text("console.log(1)")
    (tmp_path / "sw.js").write_text("self.addEventListener('push', () => {})")
    (tmp_path / "manifest.webmanifest").write_text("{}")
    api.app.state.core.settings = api.settings.model_copy(update={"web_dist_dir": str(tmp_path)})
    return tmp_path


async def test_web_app_served_with_strict_csp(api, dist):
    r = await api.c.get("/")
    assert r.status_code == 307 and r.headers["location"] == "/app/"
    for path in ("/app/", "/app/trade", "/app/settings/devices"):
        r = await api.c.get(path)
        assert r.status_code == 200 and "<title>app</title>" in r.text, path
        assert r.headers["content-type"].startswith("text/html")
        csp = r.headers["content-security-policy"]
        assert "script-src 'self'" in csp and "unsafe-inline" not in csp
        assert r.headers["cache-control"] == "no-store"
    r = await api.c.get("/app/assets/index-abc123.js")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/javascript")
    assert "immutable" in r.headers["cache-control"]
    r = await api.c.get("/app/sw.js")
    assert r.headers["service-worker-allowed"] == "/app/"
    assert r.headers["cache-control"] == "no-store"
    r = await api.c.get("/app/manifest.webmanifest")
    assert r.headers["content-type"].startswith("application/manifest+json")
    assert (await api.c.get("/app/assets/missing.js")).status_code == 404
    assert (await api.c.get("/app/..%2F..%2Fpyproject.toml")).status_code == 404
    # API responses keep the API CSP
    assert (
        (await api.c.get("/health"))
        .headers["content-security-policy"]
        .startswith("default-src 'none'")
    )


async def test_web_app_not_built(api, tmp_path):
    api.app.state.core.settings = api.settings.model_copy(update={"web_dist_dir": str(tmp_path)})
    r = await api.c.get("/app/")
    assert r.status_code == 503 and r.json()["detail"]["error"] == "web_not_built"

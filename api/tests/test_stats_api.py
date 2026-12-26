"""GET /stats/mine: your own round trips only, with plan, slippage, R and fees."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from engine.common import jsonx


async def test_report_card_counts_only_your_trades(api):
    await api.pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, $1::jsonb)",
        jsonx.dumps(
            {"maker_commission_rate": "0.0002", "taker_commission_rate": "0.0005"}
        ).decode(),
    )
    t0 = datetime.now(UTC) - timedelta(days=2)
    # your limit buy at 50,000 with a stop at 49,700 filled at 50,010; stopped at 49,690
    await api.pool.execute(
        "INSERT INTO order_intents (id, idempotency_key, client_order_id, origin, action, symbol,"
        " params, status, created_at) VALUES (gen_random_uuid(), 'k', 'c1', 'manual', 'place',"
        " 'BTCUSD', $1::jsonb, 'done', $2)",
        jsonx.dumps({"side": "buy", "size": 100, "kind": "limit", "limit_price": "50000",
                     "bracket_stop_loss_price": "49700"}).decode(),
        t0,
    )  # fmt: skip
    await api.pool.execute(
        "INSERT INTO orders (id, origin, symbol, side, order_type, size, state, stop_price,"
        " stop_order_type, raw) VALUES (9, 'manual', 'BTCUSD', 'sell', 'market_order', 100,"
        " 'closed', 49700, 'stop_loss_order', '{}')"
    )
    fills = [
        ("f1", None, "c1", "manual", "buy", 100, "50010", "taker", t0),
        ("f2", 9, None, "manual", "sell", 100, "49690", "taker", t0 + timedelta(hours=1)),
        # a bot round trip: not yours
        ("f3", None, None, "bot", "buy", 100, "50000", "taker", t0 + timedelta(hours=2)),
        ("f4", None, None, "bot", "sell", 100, "51000", "taker", t0 + timedelta(hours=3)),
    ]
    await api.pool.executemany(
        "INSERT INTO fills (fill_id, order_id, client_order_id, origin, side, size, price, role,"
        " ts, symbol) VALUES ($1,$2,$3,$4,$5,$6,$7::numeric,$8,$9,'BTCUSD')",
        fills,
    )
    await api.create_user()
    await api.login()
    r = await api.c.get("/stats/mine?days=30")
    assert r.status_code == 200, r.text
    card = r.json()
    assert card["summary"]["trades"] == 1
    (t,) = card["trades"]
    assert t["origin"] == "manual" and t["side"] == "long"
    assert Decimal(str(t["pnl"])) == Decimal("-32")  # 100 x 0.001 x -320
    assert Decimal(str(t["slip_entry_bps"])) == Decimal(2)  # 10 worse than the 50,000 limit
    assert Decimal(str(t["slip_exit_bps"])) == Decimal(2)  # 10 under the 49,700 stop
    assert Decimal(str(t["r"])) == Decimal("-1.07")  # -320 / 300
    assert Decimal(str(t["fees"])) == Decimal("4.985")  # (5001 + 4969) x 0.0005
    assert t["trend"] is None  # no candles stored
    assert card["guard"] == {"bad_hours": "", "mode": "off"}


async def test_edges_lists_strategies_against_their_record(api):
    await api.pool.executemany(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, closed_at, r_mult, result)"
        " VALUES ('paper', 'ob_zones_7m', 'BTCUSD', 'buy', 1, 50000, 49700, 51000, 10, 'x',"
        " now() - make_interval(hours => $1), $2, 'sl')",
        [(i, -1.0 if i < 20 else 1.0) for i in range(60)],
    )
    await api.create_user()
    await api.login()
    d = (await api.c.get("/stats/edges")).json()
    assert d["mode"] == "alert" and d["recent"] == 20
    (row,) = d["strategies"]
    assert row["strategy"] == "ob_zones_7m" and row["fading"] is True and row["recent_r"] == -1.0
    assert row["flagged"] is None and row["skipped"] is False


async def test_time_machine_odds_for_a_plan(api):
    """POST /stats/odds: replays from the last 60 days of 5-minute bars, and refusals."""
    import random

    now = datetime.now(UTC).replace(second=0, microsecond=0)
    r = random.Random(3)  # noqa: S311
    rows, px = [], 100_000.0
    for i in range(8 * 1440, 0, -1):  # 8 days of 1-minute candles
        o = px
        c = px * (1 + r.gauss(0, 0.0006))
        rows.append(("BTCUSD", "1m", now - timedelta(minutes=i), o, max(o, c) * 1.0002,
                     min(o, c) * 0.9998, c))  # fmt: skip
        px = c
    await api.pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
        " source) VALUES ($1, $2, $3, $4, $5, $6, $7, 0, false, 't')",
        rows,
    )
    await api.create_user()
    await api.login()
    plan = {"symbol": "BTCUSD", "side": "buy", "entry": px, "stop": px * 0.99,
            "target": px * 1.02, "hours": 4}  # fmt: skip
    res = await api.req("POST", "/stats/odds", json=plan)
    assert res.status_code == 200, res.text
    o = res.json()
    assert o["replays"] == 10_000 and o["rr"] == 2.0 and o["side"] == "long"
    assert abs(o["target_first"] + o["stop_first"] + o["neither"] - 100) < 0.2
    assert o["history"]["days"] >= 6 and "not a prediction" in o["text"]
    bad = await api.req("POST", "/stats/odds", json={**plan, "stop": px * 1.01})
    assert bad.status_code == 422 and "stop < entry < target" in bad.json()["detail"]["detail"]
    none = await api.req("POST", "/stats/odds", json={**plan, "symbol": "XAUTUSD"})
    assert none.status_code == 422 and "not enough XAUTUSD" in none.json()["detail"]["detail"]

    # the chart's order card: both sides from one load, each the same as a single ask
    both = await api.req("POST", "/stats/odds/both", json={
        "symbol": "BTCUSD", "entry": px, "stop_dist": px * 0.01, "target_dist": px * 0.02,
        "hours": 4})  # fmt: skip
    assert both.status_code == 200, both.text
    b = both.json()
    assert b["long"]["rr"] == 2.0 and b["short"]["rr"] == 2.0
    assert b["long"]["replays"] == b["short"]["replays"] == 10_000 and b["hours"] == 4
    for k in ("long", "short"):
        s = b[k]
        assert abs(s["target_first"] + s["stop_first"] + s["neither"] - 100) < 0.2
    nobars = await api.req("POST", "/stats/odds/both", json={
        "symbol": "XAUTUSD", "entry": 2650, "stop_dist": 10, "target_dist": 20})  # fmt: skip
    assert nobars.status_code == 422
    wide = await api.req("POST", "/stats/odds/both", json={
        "symbol": "BTCUSD", "entry": 100, "stop_dist": 150, "target_dist": 20})  # fmt: skip
    assert wide.status_code == 422 and "positive" in wide.json()["detail"]["detail"]
    zero = await api.req("POST", "/stats/odds/both", json={
        "symbol": "BTCUSD", "entry": px, "stop_dist": 0, "target_dist": 20})  # fmt: skip
    assert zero.status_code == 422  # validation

    # Jarvis sees the same numbers (read tool; the price now from mark_prices)
    from engine.jarvis import tools as T

    await api.pool.execute(
        "INSERT INTO mark_prices (symbol, ts, price) VALUES ('BTCUSD', now(), $1)", px
    )
    tier, text, ok = await T.run_tool(
        T.Ctx(api.pool, None, None), "odds_both_sides",
        {"symbol": "BTCUSD", "stop_points": px * 0.01, "target_points": px * 0.02, "hours": 4},
    )  # fmt: skip
    assert tier == "read" and ok and "LONG:" in text and "SHORT:" in text, text
    _, missing, _ = await T.run_tool(T.Ctx(api.pool, None, None), "odds_both_sides",
                                     {"symbol": "BTCUSD"})  # fmt: skip
    assert "distances" in missing

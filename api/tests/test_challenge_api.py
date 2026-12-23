"""GET /stats/challenge: the app's graded calls against your closed trades in R before fees, and
the duels with a reason; Jarvis's challenge_board reads the same numbers."""

from datetime import UTC, datetime, timedelta

from engine.analysis import challenge
from engine.common import jsonx
from engine.jarvis import tools as T


async def seed(pool, now):
    await pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, '{}'::jsonb)"
    )
    t0 = now - timedelta(days=2)
    # your long at 50,000 with a stop at 49,000, closed at 51,500: +1.5R before fees
    await pool.execute(
        "INSERT INTO order_intents (id, idempotency_key, client_order_id, origin, action, symbol,"
        " params, status, created_at) VALUES (gen_random_uuid(), 'k', 'c1', 'manual', 'place',"
        " 'BTCUSD', $1::jsonb, 'done', $2)",
        jsonx.dumps({"side": "buy", "size": 100, "kind": "limit", "limit_price": "50000",
                     "bracket_stop_loss_price": "49000"}).decode(),
        t0,
    )  # fmt: skip
    hour = timedelta(hours=1)
    fills = [
        ("f1", "c1", "buy", "50000", t0),
        ("f2", None, "sell", "51500", t0 + hour),
        ("f3", None, "buy", "50000", t0 + 2 * hour),  # no planned stop: listed, not scored
        ("f4", None, "sell", "49000", t0 + 3 * hour),
    ]
    await pool.executemany(
        "INSERT INTO fills (fill_id, client_order_id, origin, side, size, price, role, ts, symbol)"
        " VALUES ($1, $2, 'manual', $3, 100, $4::numeric, 'taker', $5, 'BTCUSD')",
        fills,
    )
    calls = [
        ("a", "WAIT", "stop", t0 + timedelta(minutes=1)),  # nearest, but not an app trade
        ("b", "BUY", "target", t0 + timedelta(minutes=5)),
        ("c", "BUY", "stop", now - timedelta(days=1)),
        ("d", "BUY", "target", now - timedelta(days=60)),  # too old
        ("e", "BUY", None, now),  # still open
    ]
    await pool.executemany(
        "INSERT INTO market_calls (source, alert_id, symbol, call, idea_side, entry, stop, target,"
        " agree, against, frames, confidence, outcome, created_at, note) VALUES ('signal.x', $1,"
        " 'BTCUSD', $2, 'buy', 50000, 49000, 52000, 1, 0, 1, 'high', $3, $4,"
        " 'the 2R target 52,000.0 was reached')",
        calls,
    )


async def test_challenge_scoreboard_and_duels(api):
    assert (await api.c.get("/stats/challenge")).status_code == 401
    await seed(api.pool, datetime.now(UTC))
    assert len(await challenge.duels(api.pool, api.app.state.core.bus)) == 1
    await api.create_user()
    await api.login()
    r = await api.c.get("/stats/challenge")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["days"] == 30 and d["leader"] == "too early" and d["unscored"] == 1
    assert (d["app"]["trades"], d["app"]["wins"], d["app"]["total_r"]) == (2, 1, 1.0)
    assert (d["you"]["trades"], d["you"]["wins"], d["you"]["total_r"]) == (1, 1, 1.5)
    (duel,) = d["duels"]
    assert (duel["you_r"], duel["app_r"], duel["winner"]) == (1.5, 2.0, "app")
    assert duel["reason"] == (
        "You took less than the move gave: +1.50R against +2.0R; the app's call: the 2R target"
        " 52,000.0 was reached."
    )
    _, said, ok = await T.run_tool(T.Ctx(api.pool, None, None), "challenge_board", {})
    assert ok and "You: 1 trades with a planned stop, 1 won, +1.5R total" in said
    assert "duel" in said and "You took less than the move gave" in said

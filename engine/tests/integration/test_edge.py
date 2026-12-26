"""Edge-fading guard: alert or pause a strategy whose recent trades do clearly worse."""

from datetime import UTC, datetime, timedelta

from engine.common.trading.edge import check_edges, edge_fading
from engine.common.trading.limits import LimitStore


def test_the_rule() -> None:
    record = [1.0, -1.0, 2.0, -1.0, 1.5] * 8  # 40 trades, +0.5R average
    assert edge_fading([-1.0] * 20, record)["recent_r"] == -1.0
    assert edge_fading([0.4, -0.2] * 10, record) is None  # still making money: fine
    assert edge_fading([0.4, -0.6] * 10, record) is not None  # -0.1R vs +0.5R: clearly worse
    assert edge_fading([-1.0] * 19, record) is None  # not enough recent trades
    assert edge_fading([-1.0] * 20, record[:29]) is None  # not enough record


async def seed(pool, strategy="ob_retest", recent=-1.0, exists=True):
    if exists:
        await pool.execute("INSERT INTO strategies (name, state, paused)"
                           " VALUES ($1, 'paper', false) ON CONFLICT (name) DO NOTHING",
                           strategy)  # fmt: skip
    t0 = datetime.now(UTC) - timedelta(days=60)
    rows = []
    for i in range(60):
        r = ([1.0, -1.0, 2.0, -1.0, 1.5][i % 5]) if i < 40 else recent
        rows.append((strategy, t0 + timedelta(hours=i), r))
    await pool.executemany(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, closed_at, r_mult, result)"
        " VALUES ('paper', $1, 'BTCUSD', 'buy', 1, 50000, 49700, 51000, 10, 'x', $2, $3, 'sl')",
        rows,
    )


async def test_alert_then_quiet_for_a_week(pg_pool, bus):
    await seed(pg_pool)
    now = datetime.now(UTC)
    assert await check_edges(pg_pool, bus, now) == [{"strategy": "ob_retest", "action": "alert"}]
    msgs = await bus.read("alerts")
    assert any("edge fading" in str(m) for m in msgs)
    assert await check_edges(pg_pool, bus, now + timedelta(days=1)) == []  # told already
    assert len(await check_edges(pg_pool, bus, now + timedelta(days=8))) == 1


async def test_pause_skip_and_off(pg_pool, bus):
    await seed(pg_pool)
    await seed(pg_pool, "jarvis", exists=False)  # its own switch: only told
    await seed(pg_pool, "autopilot", exists=False)  # a removed bot: its history is left alone
    store = LimitStore(pg_pool)
    await store.set("edge_guard", "pause", actor="test")
    got = {g["strategy"]: g["action"] for g in await check_edges(pg_pool, bus, datetime.now(UTC))}
    assert got == {"ob_retest": "pause", "jarvis": "alert_only"}
    assert await pg_pool.fetchval("SELECT paused FROM strategies WHERE name = 'ob_retest'")
    await pg_pool.execute("DELETE FROM edge_checks")
    await store.set("edge_guard_skip", "ob_retest, jarvis", actor="test")
    assert await check_edges(pg_pool, bus, datetime.now(UTC)) == []
    await store.set("edge_guard_skip", "", actor="test")
    await store.set("edge_guard", "off", actor="test")
    assert await check_edges(pg_pool, bus, datetime.now(UTC)) == []

"""Live settings scored on older prices: the words, stale results, the real-money warning."""

import json

import pytest

from engine.analysis import longcheck as L
from engine.analysis import marketjournal as mj
from engine.analysis import tuneup
from engine.jarvis import tools as T


def base(avg_old, recent=0.4, trades=90, days=500, tested=""):
    return {"all": {"trades": 50, "avg_r": recent}, "first": 0.3, "second": 0.5, "tested": tested,
            "older": {"days": days, "trades": trades, "avg_r": avg_old,
                      "max_dd_pct": 9.0}}  # fmt: skip


@pytest.mark.parametrize(
    ("b", "v"),
    [
        (base(0.14), "held"),
        (base(-0.2), "lost"),
        (base(0.0), "lost"),
        (base(0.14, recent=-0.1), "fading"),
        (base(0.9, trades=29), "few"),
        ({"all": {"trades": 50, "avg_r": 1}}, "unknown"),  # a test from before this existed
        ({"all": {"trades": 50, "avg_r": 1}, "older": {"days": 0}}, "unknown"),
        ({}, "unknown"),
    ],
)
def test_the_verdict(b, v) -> None:
    assert L.verdict(b) == v


def test_the_size_is_not_part_of_what_was_tested() -> None:
    def k(**kw):
        return L.key(tuneup._saved_params("ob_zones_7m", kw))

    assert k(risk_pct=0.5) == k(risk_pct=1.0) == k(max_contracts=7)
    assert k(trail_atr=8.0) != k(trail_atr=10.0)


async def store(pool, name, b):
    p = json.loads(await pool.fetchval("SELECT params FROM strategies WHERE name = $1", name))
    b = b | {"tested": L.key(tuneup._saved_params(name, p))}
    await pool.execute(
        "INSERT INTO strategy_tuneups (strategy, days, base, verdict) VALUES ($1, 180, $2, 'keep')",
        name, json.dumps(b),
    )  # fmt: skip


async def test_real_money_warning_and_jarvis(pg_pool, bus):
    await pg_pool.execute("UPDATE strategies SET state = 'research', paused = false")
    await store(pg_pool, "ob_bands", base(-0.2))
    await store(pg_pool, "ob_zones_7m", base(0.14))
    rows = await L.latest(pg_pool)
    assert rows["ob_bands"]["verdict"] == "lost"
    assert L.warnings(rows) == []  # nothing trades real money

    await pg_pool.execute("UPDATE strategies SET state = 'live' WHERE name LIKE 'ob_%'")
    (w,) = L.warnings(await L.latest(pg_pool))
    assert "lost on older prices: -0.20R a trade over 90 trades in the 500 days before" in w
    _, said, ok = await T.run_tool(T.Ctx(pg_pool, bus, None), "strategy_tuneup", {})
    assert (
        ok
        and w in said
        and "[TRADES REAL MONEY]" in said
        and "OB zones (3m, trailing): held" in said
    )

    await pg_pool.execute("UPDATE strategies SET paused = true WHERE name = 'ob_bands'")
    assert L.warnings(await L.latest(pg_pool)) == []
    # other settings since: the result is of the old ones
    await pg_pool.execute(
        "UPDATE strategies SET paused = false, params = '{\"trail_atr\": 7.5}'"
        " WHERE name = 'ob_bands'"
    )
    rows = await L.latest(pg_pool)
    assert rows["ob_bands"]["stale"] and not rows["ob_zones_7m"]["stale"]
    assert L.warnings(rows) == []


async def test_claudes_strategy_of_the_week_is_not_one_that_lost_before(pg_pool):
    await pg_pool.execute("DELETE FROM strategy_tuneups")
    await store(pg_pool, "ob_bands", base(-0.2) | {"first": 0.9, "second": 0.9})
    assert ", but lost on older prices" in (await mj.strategy_of_week(pg_pool))[2]
    await store(pg_pool, "ob_zones_7m", base(0.14))
    name, _, why = await mj.strategy_of_week(pg_pool)
    assert name == "ob_zones_7m" and "older" not in why

"""The quality book: one position per symbol out of its members' paper trades, the morning line
with a reason when nothing traded; STRONG alerts opened as paper trades once."""

from datetime import UTC, datetime, timedelta

import pytest

from engine.agents.setups import SetupsAgent
from engine.analysis import morning
from engine.analysis import qualitybook as Q
from engine.jarvis import tools as T

NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture
async def pool(pg_pool):
    await pg_pool.execute("DELETE FROM bot_trades")
    await pg_pool.execute(
        "UPDATE strategies SET state = 'paper', paused = false WHERE name = ANY($1::text[])",
        [*Q.MEMBERS, *Q.WATCHED],
    )
    return pg_pool


async def trade(pool, strategy, start_h, end_h, r=1.0, symbol="BTCUSD", mode="paper", result="tp"):
    """Filled `start_h` hours ago, closed `end_h` hours ago (None = open)."""
    closed = None if end_h is None else NOW - timedelta(hours=end_h)
    await pool.execute(
        "INSERT INTO bot_trades (setup_id, strategy, symbol, side, mode, size, entry, stop_loss,"
        " take_profit, risk_usd, opened_at, filled_at, closed_at, result, r_mult) VALUES"
        " ($1, $2, $3, 'buy', $4, 1, 100, 99, 102, 1, $5, $5, $6, $7, $8)",
        f"{strategy}{symbol}{start_h}{mode}", strategy, symbol, mode,
        NOW - timedelta(hours=start_h), closed,
        None if closed is None else result, None if closed is None else r,
    )  # fmt: skip


async def test_one_position_per_symbol_and_only_members(pool):
    await trade(pool, "ob_zones_7m", 50, 40, 2.0)
    await trade(pool, "confluence_wide", 45, 30, 2.0)  # while the first was open: not counted
    await trade(pool, "confluence_wide", 40, 20, -1.0)  # right when it closed: counted
    await trade(pool, "confluence", 15, 14, 5.0)  # not a member
    await trade(pool, "ob_zones_7m", 12, 11, 5.0, mode="live")  # not paper
    await trade(pool, "conviction_4h", 48, 47, -1.0)  # watched
    await trade(pool, "ob_zones_7m", 5, None)
    b = await Q.board(pool, 30)
    assert (b["trades"], b["wins"], b["total_r"], b["open"]) == (2, 1, 1.0, 1)
    assert [t["strategy"] for t in b["list"]] == ["ob_zones_7m", "confluence_wide", "ob_zones_7m"]
    m = {x["strategy"]: x for x in b["members"]}
    assert (m["confluence_wide"]["trades"], m["conviction_4h"]["total_r"]) == (1, -1.0)
    assert m["conviction_4h"]["in_book"] is False


async def test_a_trade_before_the_period_still_blocks(pool):
    await trade(pool, "ob_zones_7m", 24 * 8, 24 * 2, 1.0)
    await trade(pool, "confluence_wide", 24 * 5, 24 * 1, 1.0)
    b = await Q.board(pool, 7)
    assert b["trades"] == 1 and b["list"][0]["strategy"] == "ob_zones_7m"


async def test_the_morning_line(pool):
    a, z = NOW - timedelta(hours=24), NOW
    assert await Q.day_line(pool, a, z) == (
        "Quality book (paper): no trade. Confluence with room (4x stop, trailing): no setup;"
        " OB zones (7m, trailing): no setup; OB bands (vj_bayes_ob): no setup."
    )
    await pool.execute("UPDATE strategies SET paused = true WHERE name = 'confluence_wide'")
    await pool.execute(
        "INSERT INTO strategy_events (ts, name, kind, detail) VALUES"
        " ($1, 'ob_zones_7m', 'skip', '{\"why\": \"news blackout\"}')", NOW - timedelta(hours=2),
    )  # fmt: skip
    line = await Q.day_line(pool, a, z)
    assert (
        "OB zones (7m, trailing) skipped a signal (news blackout)" in line
        and "trailing) is paused" in line
    )
    await trade(pool, "ob_zones_7m", 20, 3, 1.5)
    line = await Q.day_line(pool, a, z)
    assert line == "Quality book (paper): 1 opened, 1 closed for +1.50R after fees."
    assert "Quality book (paper)" in await morning.build(pool)


async def test_jarvis_reads_it(pool, bus):
    await trade(pool, "ob_zones_7m", 20, 3, 1.5)
    _, said, ok = await T.run_tool(T.Ctx(pool, bus, None), "quality_book", {})
    assert ok and "1 closed trades, 1 won, +1.50R after fees" in said and "Too few to judge" in said


async def call(pool, key, review, *, conf="high", age_s=10, side="buy"):
    await pool.execute(
        "INSERT INTO market_calls (created_at, source, alert_id, symbol, call, idea_side, entry,"
        " stop, target, agree, against, frames, confidence, review, exits) VALUES (now() -"
        " make_interval(secs => $1), 'signal.strong', $2, 'BTCUSD', 'BUY', $3, 50000, 49500,"
        " 500000, 0, 0, 0, $4, $5, $6::jsonb)",
        float(age_s), key, side, conf, review,
        '{"stop0": "49500", "atr": "333", "mult": 5, "after_r": 1, "be_r": 0}',
    )  # fmt: skip


async def test_a_strong_alert_is_paper_traded_once(pool, bus):
    a = SetupsAgent(pool, bus, ["BTCUSD"], "http://x")
    await call(pool, "held", "hold: stretched")
    await call(pool, "medium", None, conf="medium")
    await call(pool, "old", "send: fine", age_s=3600)
    assert await a.conviction_paper() == 0
    await call(pool, "sent", "not reviewed by Claude (it is off)")
    assert await a.conviction_paper() == 1
    assert await a.conviction_paper() == 0
    t = await pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'conviction_4h'")
    assert (t["mode"], t["side"], float(t["stop_loss"]), float(t["take_profit"])) == (
        "paper", "buy", 49500.0, 500000.0)  # fmt: skip
    assert "333" in str(t["trail"])  # managed with the alert's own trailing exit
    await pool.execute("UPDATE bot_trades SET closed_at = now(), result = 'sl'")
    assert await a.conviction_paper() == 0  # closed already: not opened again
    await pool.execute("UPDATE strategies SET paused = true WHERE name = 'conviction_4h'")
    await call(pool, "later", "send: ok", age_s=1)
    assert await a.conviction_paper() == 0

"""Quality trades only, on paper: who may open a trade, and that live never looks at it."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from engine.analysis import paperquality as P
from engine.analysis import qualitybook
from engine.common.trading import entryguard
from engine.common.trading.entryguard import entry_block
from engine.jarvis import book, changes
from engine.jarvis import tools as T
from engine.strategies.registry import CONVICTION_STRATEGY, WIDE_STRATEGY

pytestmark = pytest.mark.as_shipped
LIM = SimpleNamespace(news_blackout_min=0)


async def gate(pool, strategy, mode="paper", side="buy"):
    return await entry_block(pool, LIM, strategy, mode, datetime.now(UTC), "BTCUSD", side,
                             (50_000, 49_000, 52_000))  # fmt: skip


async def trade(pool, strategy, r=None, n=0):
    await pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss, take_profit,"
        " risk_usd, setup_id, filled_at, closed_at, r_mult, result) VALUES ('paper', $1, 'BTCUSD',"
        " 'buy', 1, 50000, 49000, 52000, 1, $2, now(), CASE WHEN $3::numeric IS NULL THEN NULL"
        " ELSE now() END, $3, CASE WHEN $3::numeric IS NULL THEN NULL ELSE 'sl' END)",
        strategy, f"{strategy}:{n}", r,
    )  # fmt: skip


async def test_only_the_best_open_paper_trades_and_the_rest_are_scored(pg_pool):
    assert await P.enabled(pg_pool)  # as shipped: the owner asked for it
    assert await gate(pg_pool, CONVICTION_STRATEGY) is None
    assert await gate(pg_pool, WIDE_STRATEGY) is None
    for s in ("ob_bands", "ob_zones_7m", "conviction_calm", "ai_idea_7"):
        assert (await gate(pg_pool, s) or "").startswith("quality only:")
    # the other bots keep their state, and the board says why they wait
    m = {x["strategy"]: x for x in await qualitybook.members(pg_pool)}
    assert m[WIDE_STRATEGY]["on"] and not m["ob_bands"]["on"]
    await pg_pool.execute("UPDATE entry_blocks SET outcome = 'sl' WHERE strategy = 'ob_bands'")
    b = await P.board(pg_pool)
    assert {h["strategy"]: (h["n"], h["saved"]) for h in b["held"]}["ob_bands"] == (1, 1)
    assert "1 would have hit the stop" in P.text(b)
    await P.switch(pg_pool, False, "owner")
    assert await gate(pg_pool, "ob_bands") is None


async def test_live_never_looks_at_it(pg_pool, monkeypatch):
    async def boom(*a):
        raise AssertionError("live asked the paper switch")

    async def closed(*a):
        return None

    monkeypatch.setattr(P, "block", boom)
    monkeypatch.setattr(entryguard, "circuit_breaker", closed)
    for mode in ("live", "live_small"):
        assert await gate(pg_pool, "ob_bands", mode) is None


async def test_one_at_a_time_and_a_broken_one_stops(pg_pool):
    await trade(pg_pool, "ob_bands")  # an old trade of a held-back bot blocks nothing
    assert await gate(pg_pool, WIDE_STRATEGY) is None
    await trade(pg_pool, CONVICTION_STRATEGY)
    assert "one trade at a time" in (await gate(pg_pool, WIDE_STRATEGY) or "")
    await pg_pool.execute("UPDATE bot_trades SET closed_at = now(), r_mult = 1, result = 'tp'")
    for i in range(60):
        await trade(pg_pool, WIDE_STRATEGY, -1, i)
    assert "bad luck" in (await gate(pg_pool, WIDE_STRATEGY) or "")


async def test_jarvis_paper_book_waits_and_its_tools(pg_pool, bus):
    s = SimpleNamespace(jarvis_paper=True)
    with pytest.raises(book.Refused, match="quality only"):
        await book.open_trade(pg_pool, bus, s, symbol="BTCUSD", side="buy", stop=49_000,
                              target=53_000, setup="other", reason="x")  # fmt: skip
    c = T.Ctx(pool=pg_pool, bus=bus, settings=None, task_id=None)
    why = {"reason": "the paper bots lose"}
    assert "ON" in (await T.run_tool(c, "paper_quality", {}))[1]
    assert "already" in (await T.run_tool(c, "paper_quality_only", why))[1]
    ask = {"kind": "paper_all", "why": "the owner wants more data"}
    assert "waiting for the owner" in (await T.run_tool(c, "propose", ask))[1]
    assert await P.enabled(pg_pool)  # a card alone changes nothing
    await P.switch(pg_pool, False, "owner")
    assert "(change #" in (await T.run_tool(c, "paper_quality_only", why))[1]
    assert await P.enabled(pg_pool)
    cid = await pg_pool.fetchval("SELECT max(id) FROM jarvis_changes")
    assert (await changes.undo(pg_pool, cid, "owner"))[0]
    assert not await P.enabled(pg_pool)

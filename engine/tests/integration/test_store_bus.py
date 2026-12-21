import time
from datetime import UTC, datetime
from decimal import Decimal

from engine.common.db import migrate
from engine.common.marketdata.events import (
    BookSnapshot,
    Candle,
    FundingRate,
    MarkPrice,
    Trade,
)
from engine.common.marketdata.store import MarketDataStore
from engine.common.products import Product

# Rows in ticks/mark_prices/orderbook_snapshots older than the Timescale retention window are
# deleted by a background job, so these tests use current timestamps.
NOW_S = int(time.time())
NOW_US = NOW_S * 1_000_000 + 937_759


def candle(start, close="100", source_closed=True):
    return Candle(
        "BTCUSD",
        "1m",
        start,
        Decimal("1"),
        Decimal("200"),
        Decimal("1"),
        Decimal(close),
        Decimal("5"),
        closed=source_closed,
    )


async def test_migrations_idempotent(pg_pool):
    assert await migrate(pg_pool) == []  # already applied by fixture
    async with pg_pool.acquire() as c:
        tables = {
            r["tablename"]
            for r in await c.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        }
    assert {
        "candles",
        "ticks",
        "orderbook_snapshots",
        "mark_prices",
        "funding_rates",
        "data_gaps",
        "products",
        "system_events",
        "schema_migrations",
    } <= tables


async def test_trades_marks_batched_and_deduped(pg_pool):
    s = MarketDataStore(pg_pool)
    t = Trade("BTCUSD", Decimal("48161.5"), Decimal("30"), "taker", NOW_US)
    s.add_trade(t)
    s.add_trade(t)  # replay after reconnect
    s.add_mark(MarkPrice("BTCUSD", Decimal("48152.49534565"), NOW_US + 1))
    assert s.pending == 3
    await s.flush()
    assert s.pending == 0
    s.add_trade(t)
    await s.flush()
    async with pg_pool.acquire() as c:
        assert await c.fetchval("SELECT count(*) FROM ticks") == 1
        assert await c.fetchval("SELECT price FROM mark_prices") == Decimal("48152.49534565")
        ts = await c.fetchval("SELECT ts FROM ticks")
    assert ts == datetime.fromtimestamp(NOW_S, tz=UTC).replace(microsecond=937_759)


async def test_rest_candle_wins_over_ws(pg_pool):
    s = MarketDataStore(pg_pool)
    await s.upsert_candles([candle(60, "100")], "ws")
    await s.upsert_candles([candle(60, "101")], "rest")
    await s.upsert_candles([candle(60, "999")], "ws")  # must not overwrite REST
    rows = await s.candles_between("BTCUSD", "1m", 0, 1000)
    assert len(rows) == 1
    assert rows[0]["close"] == Decimal("101") and rows[0]["source"] == "rest"
    assert rows[0]["start_s"] == 60


async def test_last_closed_candle(pg_pool):
    s = MarketDataStore(pg_pool)
    assert await s.last_candle_start("BTCUSD", "1m") is None
    await s.upsert_candles([candle(60), candle(120)], "rest")
    await s.upsert_candles([candle(180, source_closed=False)], "ws")
    assert await s.last_candle_start("BTCUSD", "1m") == 120
    assert await s.last_candle_start("BTCUSD", "1m", closed_only=False) == 180


async def test_snapshot_funding_gaps_products(pg_pool):
    s = MarketDataStore(pg_pool)
    await s.add_book_snapshot(BookSnapshot("BTCUSD", 5, [("100", "1")], [("101", "2")], NOW_US))
    await s.add_funding(FundingRate("BTCUSD", Decimal("0.01"), 28800, NOW_US + 10**9, NOW_US))
    gid = await s.open_gap("ws_public", datetime(2026, 1, 1, tzinfo=UTC), "heartbeat timeout")
    await s.close_gap(gid, datetime(2026, 1, 1, 0, 1, tzinfo=UTC), backfilled=True)
    await s.open_gap("ws_private", datetime(2026, 1, 2, tzinfo=UTC), "crash")
    assert await s.close_open_gaps("ws_private", datetime(2026, 1, 2, 0, 5, tzinfo=UTC)) == 1
    await s.upsert_products([Product(id=27, symbol="BTCUSD", tick_size="0.5")])
    await s.upsert_products([Product(id=27, symbol="BTCUSD", tick_size="1.0")])
    await s.add_system_event("system_status", {"status": "live"})
    async with pg_pool.acquire() as c:
        assert await c.fetchval("SELECT bids::text FROM orderbook_snapshots") == '[["100", "1"]]'
        assert await c.fetchval("SELECT count(*) FROM data_gaps WHERE gap_end IS NULL") == 0
        assert await c.fetchval("SELECT tick_size FROM products WHERE id = 27") == Decimal("1.0")


async def test_bus_publish_read_and_health(bus):
    t = Trade("BTCUSD", Decimal("1.5"), Decimal("2"), "maker", 1)
    await bus.publish(t)
    await bus.publish_many([t, t])
    entries = await bus.read("md.trades")
    assert len(entries) == 3
    _, kind, data = entries[0]
    assert kind == "trade" and data["price"] == "1.5"
    await bus.heartbeat("market_data", {"ok": True}, ttl_s=5)
    assert await bus.health("market_data") == {"ok": True}
    assert await bus.health("nope") is None


async def test_timescale_hypertables_when_required(pg_pool):
    """CI runs against the TimescaleDB image and sets DELTA_TEST_REQUIRE_TIMESCALE=1."""
    import os

    import pytest

    async with pg_pool.acquire() as c:
        has_ts = await c.fetchval("SELECT count(*) FROM pg_extension WHERE extname='timescaledb'")
        if not has_ts:
            if os.environ.get("DELTA_TEST_REQUIRE_TIMESCALE") == "1":
                pytest.fail("TimescaleDB required but not installed")
            pytest.skip("TimescaleDB not available here")
        hyper = {
            r["hypertable_name"]
            for r in await c.fetch(
                "SELECT hypertable_name FROM timescaledb_information.hypertables"
            )
        }
        jobs = await c.fetchval(
            "SELECT count(*) FROM timescaledb_information.jobs "
            "WHERE proc_name IN ('policy_compression', 'policy_retention')"
        )
    assert {"ticks", "orderbook_snapshots", "mark_prices", "candles", "funding_rates",
            "book_walls"} <= hyper  # fmt: skip
    assert jobs == 7  # 3 compression + 3 retention (0001) + book_walls retention (0062)

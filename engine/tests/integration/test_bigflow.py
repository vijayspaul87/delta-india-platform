"""Big buyers and sellers: order book walls and big trades (engine/analysis/bigflow.py)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from engine.analysis.bigflow import _walls_view, big_trades, bigflow, bigflow_text, find_walls
from engine.common.marketdata.orderbook import OrderBook
from engine.jarvis import tools as T


def book(mid: float, step: float, n: int, size: float, extra: dict[float, float]):
    bids = [(D(str(mid - step * (i + 1))), D(str(extra.get(mid - step * (i + 1), size))))
            for i in range(n)]  # fmt: skip
    asks = [(D(str(mid + step * (i + 1))), D(str(extra.get(mid + step * (i + 1), size))))
            for i in range(n)]  # fmt: skip
    return bids, asks


def test_find_walls_picks_the_big_levels_near_the_price():
    # BTC at 50,000, a level every $5 for $1,000 each way; buckets are $25 wide (0.05 %)
    bids, asks = book(50_000, 5, 200, 100, {49_800: 9_000, 50_300: 6_000, 49_000: 50_000})
    w = find_walls(bids, asks)
    buy = [x for x in w if x["side"] == "buy"]
    sell = [x for x in w if x["side"] == "sell"]
    assert [x["price"] for x in buy] == [49_800.0]  # 49,000 is outside the 1.5 % band
    assert [x["price"] for x in sell] == [50_300.0]
    assert buy[0]["size"] == 9_000 + 4 * 100  # the whole bucket
    assert buy[0]["mult"] > 4
    # a flat book has no walls; a crossed or thin one is not read
    assert find_walls(*book(50_000, 5, 200, 100, {})) == []
    assert find_walls([(D(101), D(1))], [(D(100), D(1))]) == []
    assert find_walls(*book(50_000, 5, 3, 100, {49_995: 9_000})) == []


def test_big_trades_are_far_above_the_usual():
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    groups = [{"ts": t0 + timedelta(seconds=i), "side": "buy", "size": 10.0 + i % 5,
               "price": 100.0, "prints": 1} for i in range(200)]  # fmt: skip
    groups += [
        {"ts": t0 + timedelta(seconds=500), "side": "sell", "size": 900.0, "price": 99.0,
         "prints": 6},
        {"ts": t0 + timedelta(seconds=300), "side": "buy", "size": 400.0, "price": 101.0,
         "prints": 3},
    ]  # fmt: skip
    big, cut = big_trades(groups)
    assert [g["size"] for g in big] == [400.0, 900.0]  # oldest first
    assert cut >= 120  # at least 10x the median (12)
    assert big_trades(groups[:10]) == ([], 0.0)  # too few to judge
    # few trades: two big ones are both found (the percentile would cut the smaller one)
    few, _ = big_trades(groups[:40] + groups[-2:])
    assert [g["size"] for g in few] == [400.0, 900.0]


def test_order_book_levels_give_the_whole_book():
    ob = OrderBook("BTCUSD", verify_checksum=False)
    ob.apply({"action": "snapshot", "seq": 1, "ts": 1, "b": [["100", "5"], ["99", "7"]],
              "a": [["101", "3"]]})  # fmt: skip
    bids, asks = ob.levels()
    assert sorted(bids) == [(D(99), D(7)), (D(100), D(5))] and asks == [(D(101), D(3))]


async def test_bigflow_reads_walls_and_ticks(pg_pool, bus):
    now = datetime.now(UTC)
    await pg_pool.execute(
        "INSERT INTO products (id, symbol, contract_value, raw) VALUES (84, 'BTCUSD', 0.001, '{}') "
        "ON CONFLICT (symbol) DO UPDATE SET contract_value = 0.001"
    )
    # a buy wall that stood 5 minutes and is still there; a sell wall pulled 3 minutes ago
    rows = []
    for k in range(11):
        ts = now - timedelta(seconds=300 - 30 * k)
        rows.append((ts, "BTCUSD", "buy", D(49_800), D(49_800), D(9_400), 23.5))
        if k <= 4:
            rows.append((ts, "BTCUSD", "sell", D(50_300), D(50_300), D(6_000), 15.0))
    await pg_pool.executemany(
        "INSERT INTO book_walls (ts, symbol, side, price, bucket, size, mult) "
        "VALUES ($1, $2, $3, $4, $5, $6, $7)",
        rows,
    )
    # 60 small prints, then one big sell sweeping three levels in the same second
    ticks = [(now - timedelta(minutes=90, seconds=-i * 20), "BTCUSD", D(50_000), D(10 + i % 3),
              "taker" if i % 2 else "maker") for i in range(60)]  # fmt: skip
    big_t = now - timedelta(minutes=10)
    ticks += [(big_t, "BTCUSD", D(50_000 - i), D(3_000), "maker") for i in range(3)]
    await pg_pool.executemany(
        "INSERT INTO ticks (ts, symbol, price, size, buyer_role) VALUES ($1, $2, $3, $4, $5)",
        ticks,
    )
    d = await bigflow(pg_pool, "BTCUSD", hours=24)
    live = [w for w in d["walls"] if w["live"]]
    assert [(w["side"], w["price"]) for w in live] == [("buy", 49_800.0)]
    assert live[0]["usd"] == round(9_400 * 0.001 * 49_800, 2) and live[0]["minutes"] == 5.0
    gone = [w for w in d["walls"] if not w["live"]]
    assert gone[0]["side"] == "sell" and gone[0]["seen"] == 5
    (t,) = d["trades"]
    assert t["side"] == "sell" and t["size"] == 9_000 and t["prints"] == 3
    assert t["time"] == int(big_t.replace(microsecond=0).timestamp())
    text = bigflow_text(d)
    assert "BUY wall (support) at 49800" in text and "Pulled recently: a sell wall" in text
    assert "1 big sells" in text
    _, said, ok = await T.run_tool(T.Ctx(pg_pool, bus, 0), "big_players", {"symbol": "BTCUSD"})
    assert ok and "BUY wall" in said
    # the chart's "What's happening" read uses the same big trades (no candles here yet)
    _, said, ok = await T.run_tool(T.Ctx(pg_pool, bus, 0), "chart_story", {"symbol": "BTCUSD"})
    assert ok and said.startswith("What's happening on BTCUSD") and "big sellers lead" in said
    # nothing recorded for gold
    e = bigflow_text(await bigflow(pg_pool, "XAUTUSD"))
    assert "No walls" in e and "No big trades" in e


async def test_market_data_agent_records_walls_from_its_book(pg_pool, bus):
    from engine.agents.market_data.agent import MarketDataAgent, MarketDataConfig
    from engine.common.marketdata.store import MarketDataStore

    cfg = MarketDataConfig(public_ws_url="ws://x", private_ws_url="ws://x", symbols=["BTCUSD"])
    agent = MarketDataAgent(cfg, rest=None, store=MarketDataStore(pg_pool), bus=bus)  # type: ignore[arg-type]
    bids, asks = book(50_000, 5, 200, 100, {49_800: 9_000})
    agent.books["BTCUSD"].apply({"action": "snapshot", "seq": 1, "ts": 1,
                                 "b": [[str(p), str(s)] for p, s in bids],
                                 "a": [[str(p), str(s)] for p, s in asks]})  # fmt: skip
    await agent._record_walls()
    r = await pg_pool.fetchrow("SELECT side, price, size FROM book_walls WHERE symbol = 'BTCUSD'")
    assert (r["side"], r["price"], r["size"]) == ("buy", D(49_800), D(9_400))


def test_a_wall_keeps_its_age_while_the_bucket_grid_drifts():
    # the grid is 0.05 % of the price, so the same wall's bucket edge moves a little each time
    t0 = datetime(2026, 12, 21, 10, tzinfo=UTC)
    rows = [
        {"ts": t0 + timedelta(seconds=30 * k), "side": "buy", "price": 45_002.0,
         "bucket": 44_990.0 + (k % 3) * 4.5, "size": 900.0 + k, "mult": 6.0}
        for k in range(21)
    ]  # fmt: skip
    # another buy wall far below, and a sell wall at the same price level
    rows += [{"ts": t0 + timedelta(seconds=30 * k), "side": "buy", "price": 44_750.0,
              "bucket": 44_740.0, "size": 2_000.0, "mult": 9.0} for k in range(5, 21)]  # fmt: skip
    rows.append({"ts": t0 + timedelta(seconds=600), "side": "sell", "price": 45_002.0,
                 "bucket": 45_010.0, "size": 500.0, "mult": 4.5})  # fmt: skip
    newest = t0 + timedelta(seconds=600)
    w = _walls_view(rows, newest)
    near = next(x for x in w if x["side"] == "buy" and x["price"] == 45_002.0)
    assert near["seen"] == 21 and near["minutes"] == 10.0 and near["live"]
    far = next(x for x in w if x["price"] == 44_750.0)
    assert far["seen"] == 16 and far["minutes"] == 7.5
    assert len(w) == 3

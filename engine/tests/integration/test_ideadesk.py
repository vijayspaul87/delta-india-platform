"""Claude's idea desk on a real database: a session (fake Claude), the test gate, paper trading of
what passed, and the verdict by its paper trades."""

import math
import time
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from engine.agents.jarvis import JarvisAgent
from engine.agents.setups import SetupsAgent
from engine.agents.setups.bot import Bot
from engine.analysis import ideadesk as I
from engine.common import jsonx
from engine.common.trading.streams import ALERTS
from engine.jarvis import tools as T
from engine.strategies import rules
from engine.strategies.ta import Bar
from engine.tests.integration.test_reviewer_agent import FakeClaude, settings

NOW = datetime(2026, 12, 26, 21, 5, tzinfo=UTC)
IDEA = {"title": "Buy the break", "why": "New highs pull in buyers.", "symbol": "BTCUSD", "tf": 60,
        "side": "both", "when": [{"is": "breakout", "n": 20}], "hours_utc": [], "stop_atr": 2,
        "target_r": 0, "be_r": 0, "trail_atr": 5, "trail_after_r": 1}  # fmt: skip


def candles(days=320, swing=0.12, end=NOW):
    """Long smooth waves: breakouts pay. 5m candles."""
    t0 = int(end.timestamp()) // 86400 * 86400 - days * 86400
    out, prev = [], 50_000.0
    for i in range(days * 288):
        px = 50_000 * (1 + swing * math.sin(i / 160) + 0.002 * math.sin(i / 3))
        out.append(Bar(t0 + i * 300, prev, max(px, prev) + 5, min(px, prev) - 5, px, 10.0))
        prev = px
    return out


@pytest.fixture(scope="module")
def chart():
    return rules.Chart(candles())


async def no_early(pool, sym, c=None):
    return False


@pytest.fixture(autouse=True)
def no_download(monkeypatch):
    calls = []

    async def fill(pool, syms, days):
        calls.append(syms)

    async def fill_flow(settings, pool, syms, now):
        pass

    monkeypatch.setattr("engine.jarvis.lab.fill_history", fill)
    monkeypatch.setattr(I, "fill_flow", fill_flow)
    monkeypatch.setattr("engine.scripts.bybit_history.load_early", no_early)
    return calls


@pytest.fixture
def loaded(monkeypatch, chart):
    async def load(pool, sym, now):
        return (chart, chart.t5[-1]) if sym == "BTCUSD" else None

    monkeypatch.setattr(I, "load", load)


async def new_run(pool, status="running"):
    return await pool.fetchval(
        "INSERT INTO desk_runs (created_by, status) VALUES ('t', $1) RETURNING id", status
    )


async def test_session_tests_ideas_and_starts_paper(pg_pool, loaded, no_download, monkeypatch):
    monkeypatch.setattr(I, "STARTERS", SimpleNamespace(read_bytes=lambda: jsonx.dumps(
        [{k: v for k, v in IDEA.items() if v} | {"tf": 240, "title": "First"}])))  # fmt: skip
    bad = IDEA | {"title": "Broken", "when": [{"is": "moon"}]}
    gold = IDEA | {"title": "Gold", "symbol": "XAUTUSD"}
    fake = FakeClaude({"read": "BTC is in a wide range.", "ideas": [IDEA, bad, gold]})
    run = await I.session(settings(), pg_pool, await new_run(pg_pool), fake, NOW)
    assert run["status"] == "done" and no_download == [["BTCUSD"], ["XAUTUSD"]]
    assert len(fake.calls) == I.ROUNDS
    one, two = (c["messages"][0]["content"] for c in fake.calls)
    assert "BTCUSD now" in one and "First (BTCUSD)" in one and "only for BTCUSD" in one
    assert "refused: unknown condition 'moon'" in two and "refused: no candles to test" in two
    rows = {i["title"]: i for i in await I.ideas(pg_pool)}
    got = rows["Buy the break"]
    assert got["status"] == "paper" and got["test"]["older"]["avg_r"] > I.PASS_R
    assert run["started"] and "same rules as idea" in run["ideas"][-3]["error"]  # round 2 repeats
    # the numbers of the recent prices are never told to Claude
    exam = got["test"]["exam"]
    assert exam["n"] >= I.MIN_EXAM and f"{exam['avg_r']:+.2f}R" not in I.told(got)
    assert "exam" not in two and "last 180" not in two
    s = await pg_pool.fetchrow("SELECT * FROM strategies WHERE name = $1", f"ai_idea_{got['id']}")
    assert s["state"] == "paper" and not s["paused"]
    # a later session does not test the first batch again
    before = len(rows)
    await I.session(
        settings(), pg_pool, await new_run(pg_pool), FakeClaude({"read": "", "ideas": []}), NOW
    )
    assert len(await I.ideas(pg_pool)) == before


async def test_no_history_says_what_to_do(pg_pool, monkeypatch):
    run = await I.session(settings(), pg_pool, await new_run(pg_pool), FakeClaude({}), NOW)
    assert run["status"] == "failed" and "server.sh history 770" in run["note"]


def test_the_gate(chart):
    info, end = {"maker": 0.0002, "taker": 0.0005}, chart.t5[-1]
    assert I.judge(chart, rules.check(IDEA), info, end)["status"] == "waiting"
    fade = rules.check(
        IDEA | {"when": [{"is": "dropped", "n": 3, "x": 1}], "target_r": 2, "trail_atr": 0}
    )
    lost = I.judge(chart, fade, info, end)
    assert lost["status"] == "failed" and "exam" not in lost  # the recent prices were not touched
    rare = rules.check(IDEA | {"tf": 240, "when": [{"is": "breakout", "n": 200}]})
    assert I.judge(chart, rare, info, end)["status"] == "few"


async def test_spare_usage_gate_and_asking(pg_pool, bus, monkeypatch):
    use = {"windows": [{"name": "5h", "used": 80.0}]}

    async def read(_r):
        return use

    monkeypatch.setattr(I.claudeusage, "read", read)
    args = (pg_pool, bus.redis, bus.prefix)
    assert await I.next_run(*args, NOW) is None  # the plan is busy
    use["windows"][0]["used"] = 10.0
    assert await I.next_run(*args, NOW) is None  # one look an hour
    rid = await I.next_run(*args, NOW + timedelta(hours=1))
    assert rid is not None
    assert await I.next_run(*args, NOW + timedelta(hours=4)) is None  # once a night, past midnight
    none, msg = await I.ask_now(pg_pool, "u")
    assert none is None and "already working" in msg
    await pg_pool.execute("UPDATE desk_runs SET status = 'failed'")
    mine, _ = await I.ask_now(pg_pool, "u")
    use["windows"][0]["used"] = 99.0
    assert await I.next_run(*args, NOW.replace(hour=12)) == mine  # asked for: any hour


def test_more_ideas_tried_means_a_higher_bar():
    s = I._stats([1.5, -1.0, 1.0] * 10)
    one, ten, many = (I.not_luck(s, n) for n in (1, 10, 1000))
    assert one > 0.98 and one > ten > many and many < 0.5
    assert (
        I.not_luck(I._stats([1.0] * 5), 1) is None and I.not_luck(I._stats([1.0] * 20), 1) is None
    )
    assert I.not_luck({"n": 60, "avg_r": 0.3}, 5) is None  # saved before this test existed


async def test_flow_history_is_downloaded_once_and_used(pg_pool, monkeypatch, chart):
    monkeypatch.undo()  # the real fill_flow
    from engine.common.marketdata.backfill import MAX_PER_CALL

    asked = []

    async def get(self, symbol, resolution, start, end):
        asked.append((symbol, start))
        assert resolution == "1h" and (end - start) // 3600 <= MAX_PER_CALL
        return [{"time": t, "open": 1, "high": 1, "low": 1, "close": 1 + t % 7, "volume": None}
                for t in range(start, end, 3600)]  # fmt: skip

    monkeypatch.setattr("engine.common.delta.client.DeltaClient.get_candles", get)
    await I.fill_flow(settings(), pg_pool, ["BTCUSD"], NOW)
    first = len(asked)
    assert {s for s, _ in asked} == {"FUNDING:BTCUSD", "OI:BTCUSD"} and first >= 18
    await I.fill_flow(settings(), pg_pool, ["BTCUSD"], NOW + timedelta(hours=1))
    assert len(asked) == first + 2  # only what is new
    fl = await I.flow(pg_pool, "BTCUSD", NOW - timedelta(days=300), NOW)
    ts = [t for t, _ in fl["OI"]]
    assert ts == sorted(set(ts)) and ts[-1] <= NOW.timestamp() and len(ts) > 300 * 24
    text = I.pack(rules.Chart(chart.b5, fl), "BTCUSD", chart.t5[-1])
    assert "funding now" in text and "history starts" in text
    assert "no funding or open interest history" in I.pack(chart, "BTCUSD", chart.t5[-1])


async def test_an_idea_on_flow_needs_its_history(pg_pool, chart):
    idea = IDEA | {"when": [{"is": "oi_up", "n": 5, "x": 3}]}
    out = await I.try_idea(pg_pool, chart, chart.t5[-1], idea, "t")
    assert out["error"] == "no history for oi_up on BTCUSD"


async def early_prices(pool, bars):
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
        " source) VALUES ('BYBIT:BTCUSD', '5m', false, to_timestamp($1), $2, $3, $4, $5, $6,"
        " 'bybit')",
        [(b.time, b.open, b.high, b.low, b.close, b.volume) for b in bars],
    )  # fmt: skip


async def test_an_idea_must_also_hold_from_2020_to_2023(pg_pool, bus, chart, monkeypatch):
    async def there(pool, sym, c=None):
        return True

    monkeypatch.setattr("engine.scripts.bybit_history.load_early", there)
    first = await I.try_idea(pg_pool, chart, chart.t5[-1], IDEA | {"stop_atr": 2.1}, "t",
                             early=chart)  # fmt: skip
    b = first["test"]["before"]
    assert first["status"] == "waiting" and b["ok"] and "2020 to 2023" in first["note"]
    assert sum(n for n, _ in b["years"].values()) == b["n"] >= I.EARLY_N
    # a market that turned at every break: the same idea lost there
    await early_prices(pg_pool, chop(120))
    early = await I.early_chart(pg_pool, "BTCUSD")
    assert early and len(early.b5) == 120 * 288
    out = await I.try_idea(pg_pool, chart, chart.t5[-1], IDEA, "t")
    assert out["status"] == "failed" and out["note"] == I.BEFORE_NOTE
    assert (
        I.told(out | {"paper": {}, "id": 1}).count("2020") == 1
    )  # Claude: that it failed, no more
    # one that got on paper before this test existed takes it at the next session
    iid = await on_paper(pg_pool, title="Old")
    assert await I.recheck(pg_pool, early) == 1 and await I.recheck(pg_pool, early) == 0
    got = {i["id"]: i for i in await I.ideas(pg_pool)}[iid]
    assert got["status"] == "retired" and got["note"] == I.BEFORE_NOTE and got["paused"]
    assert await I.early_chart(pg_pool, "XAUTUSD") is None


def chop(days):
    """Small breaks that fail at once, in 2021."""
    end = datetime(2021, 6, 1, tzinfo=UTC)
    out, prev = [], 50_000.0
    for i in range(days * 288):
        px = 50_000 * (1 + 0.004 * math.sin(i / 60) + 0.0015 * math.sin(i / 47))
        t = int(end.timestamp()) - (days * 288 - i) * 300
        out.append(Bar(t, prev, max(px, prev) + 5, min(px, prev) - 5, px, 10.0))
        prev = px
    return out


async def test_the_paper_record_pays_funding(pg_pool):
    iid = await on_paper(pg_pool)
    await paper(pg_pool, iid, [1.0])
    # one contract (0.001 BTC) of 50,000 USD held over three settlements, 1 USD at risk
    await pg_pool.execute(
        "UPDATE bot_trades SET entry = 50000, opened_at = '2026-12-01T01:00Z',"
        " closed_at = '2026-12-02T01:00Z' WHERE strategy = $1", f"ai_idea_{iid}",
    )  # fmt: skip
    assert (await I.paper_rs(pg_pool))[iid] == [pytest.approx(1 - 3 * 0.0002 * 50)]


async def on_paper(pool, spec=IDEA, title="Buy the break"):
    clean = rules.check(spec)
    iid = await pool.fetchval(
        "INSERT INTO desk_ideas (created_by, symbol, title, why, spec, key, status, test)"
        " VALUES ('agent:claude', 'BTCUSD', $1, 'w', $2::jsonb, $3, 'waiting', $4::jsonb)"
        " RETURNING id",
        title, jsonx.dumps(clean).decode(), rules.same(clean) + title,
        '{"older": {"n": 60, "avg_r": 0.3, "t": 1.0}, "halves": [0.2, 0.4]}',
    )  # fmt: skip
    await I.fill_slots(pool)
    return iid


async def paper(pool, iid, rs):
    for k, r in enumerate(rs):
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, result, r_mult, closed_at) VALUES ('paper', $1,"
            " 'BTCUSD', 'buy', 1, 100, 99, 102, 1, $2, 'sl', $3, now())",
            f"ai_idea_{iid}", f"x{iid}-{k}", r,
        )  # fmt: skip


async def test_paper_trades_decide(pg_pool, bus):
    loser, winner, early, off, lucky = [await on_paper(pg_pool, title=t) for t in "abcde"]
    await paper(pg_pool, loser, [-1.0] * 10 + [0.5] * 2)
    await paper(pg_pool, winner, [1.5, -0.5, 1.0] * 10)
    await paper(pg_pool, lucky, [1.5, -1.0, 1.0] * 10)  # t 2.4: not enough as one of five
    await paper(pg_pool, early, [-1.0] * 5)
    await pg_pool.execute("UPDATE strategies SET paused = true, updated_at = now() - interval"
                          " '20 days' WHERE name = $1", f"ai_idea_{off}")  # fmt: skip
    a = SetupsAgent(pg_pool, bus, ["BTCUSD"], "http://x")
    await a.desk_review()
    st = {i["id"]: i for i in await I.ideas(pg_pool)}
    assert [st[k]["status"] for k in (loser, winner, early, off, lucky)] == [
        "retired", "proven", "paper", "retired", "paper"]  # fmt: skip
    assert st[loser]["paused"] and "lost on paper" in st[loser]["note"]
    assert not st[winner]["paused"]
    assert st[winner]["luck_paper"] >= I.SURE > st[lucky]["luck_paper"] > 0.5
    assert st[lucky]["paper"]["t"] >= I.PROVEN_T
    every = (await I.board(pg_pool))["together"]
    assert every["n"] == 77 and every["not_luck"] is not None
    said = [str(m) for m in await bus.redis.xrange(bus.prefix + ALERTS)]
    assert len(said) == 3 and any("PROVEN on paper" in m for m in said)
    assert await I.review(pg_pool) == []  # each verdict once
    _, text, ok = await T.run_tool(T.Ctx(pg_pool, bus, None), "idea_desk", {})
    assert ok and f"#{winner} b (BTCUSD): proven on paper" in text and "Paper only" in text
    assert await I.stop(pg_pool, early, "owner") and not await I.stop(pg_pool, early, "owner")


async def test_places_are_limited_and_the_strongest_goes_first(pg_pool, monkeypatch):
    monkeypatch.setattr(I, "MAX_PAPER", 1)
    first = await on_paper(pg_pool, title="a")
    weak, strong = await on_paper(pg_pool, title="b"), await on_paper(pg_pool, title="c")
    await pg_pool.execute(
        "UPDATE desk_ideas SET test = jsonb_set(test, '{older,t}', '2') WHERE id = $1", strong
    )
    await I.stop(pg_pool, first, "owner")
    assert [x["id"] for x in await I.review(pg_pool)] == [strong]
    assert await pg_pool.fetchval("SELECT status FROM desk_ideas WHERE id = $1", weak) == "waiting"


async def test_a_signal_opens_one_paper_trade_with_the_tested_exits(pg_pool, bus):
    now = time.time()
    close = int(now) // 3600 * 3600
    # 90 flat days, then a jump in the hour that just closed
    rows = []
    for k in range(20 * 24 * 60):
        t = close - (k + 1) * 60
        px = 50_000 + 40 * math.sin(t / 5000) + (900 if k < 20 else 0)
        rows.append((datetime.fromtimestamp(t, UTC), px, px + 10, px - 10, px))
    await pg_pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
        " source) VALUES ('BTCUSD', '1m', false, $1, $2, $3, $4, $5, 1, 'delta')", rows,
    )  # fmt: skip
    await pg_pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, '{}')"
    )
    iid = await on_paper(pg_pool)
    a = SetupsAgent(pg_pool, bus, ["BTCUSD"], "http://x", bot=Bot(pg_pool, bus, ["BTCUSD"]))
    assert await a.desk_paper(close + 30) == 1
    assert await a.desk_paper(close + 40) == 0  # each candle once
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades")
    trail = jsonx.loads(t["trail"]) if isinstance(t["trail"], str) else t["trail"]
    assert (t["mode"], t["strategy"], t["side"]) == ("paper", f"ai_idea_{iid}", "buy")
    assert trail["mult"] == 5 and trail["be_r"] == 0 and float(t["take_profit"]) > 400_000
    # its trades never count as the bot's
    assert (await Bot(pg_pool, bus).status())["paper"]["today"] == 0
    a._desk_seen.clear()
    assert await a.desk_paper(close + I.FRESH_S + 5) == 0  # too late: not chased
    assert await pg_pool.fetchval("SELECT count(*) FROM order_intents") == 0


async def test_agent_reports_the_session(pg_pool, bus):
    a = JarvisAgent(settings(), pg_pool, bus, FakeClaude({}))
    rid = await new_run(pg_pool)
    a._desk = (rid, SimpleNamespace(returncode=1))
    assert await a.keep_desk(NOW) == rid
    assert await pg_pool.fetchval("SELECT status FROM desk_runs WHERE id = $1", rid) == "failed"
    assert "the session failed" in str(await bus.redis.xrange(bus.prefix + ALERTS))


async def test_jarvis_tests_one_idea(pg_pool, bus, loaded):
    c = T.Ctx(pg_pool, bus, None)
    args = {k: v for k, v in IDEA.items() if v}
    tier, text, ok = await T.run_tool(c, "test_strategy_idea", args)
    assert ok and tier == "paper" and "Paper trading starts now; no real money" in text
    assert "same rules as idea" in (await T.run_tool(c, "test_strategy_idea", args))[1]
    c.outside = True
    assert "Refused" in (await T.run_tool(c, "test_strategy_idea", args))[1]
    assert "reading the charts" in (await T.run_tool(c, "ask_idea_desk", {}))[1]

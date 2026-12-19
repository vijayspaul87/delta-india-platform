"""The autopilot agent on a real database: takes an idea with a designed SL / TP, runs it to
the target, journals why in / why out, pauses after a losing streak, reviews its record."""

from datetime import UTC, datetime, timedelta

import pytest

import engine.agents.autopilot as ap
from engine.agents.autopilot import AutopilotAgent
from engine.common import jsonx
from engine.common.trading.streams import ALERTS

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=UTC)  # a Wednesday: gold open


async def world(pool, sym="BTCUSD", px=100_000.0, tick=0.5):
    await pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES ($1, $2, 'perpetual_futures', 'live', $3, 0.001,"
        ' \'{"taker_commission_rate": "0.0005", "maker_commission_rate": "0.0002"}\')',
        84 if sym == "BTCUSD" else 99,
        sym,
        tick,
    )
    start = NOW - timedelta(minutes=700)
    rows = []
    for i in range(700):
        w = px * 0.0005 * (1 if i % 2 else -1)
        rows.append((sym, start + timedelta(minutes=i), px, px + abs(w), px - abs(w), px + w / 2))
    await candles(pool, rows)


async def candles(pool, rows):
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ($1,'1m',false,$2,$3,$4,$5,$6,'t') ON CONFLICT DO NOTHING",
        rows,
    )


def fake_signals(side="buy", stop=99_500.0, status="idea", t=None, trend=None, entry=99_980.0):
    t = t or int(NOW.timestamp()) - 420
    trend = trend or ("up" if side == "buy" else "down")

    async def f(pool, sym, minutes=7, days=5, *, now=None):
        return {
            "trend": trend,
            "value_area": None,
            "signals": [{"time": t, "close_time": t + 420, "side": side, "entry": entry,
                         "stop": stop, "status": status, "why": "rejected at a demand zone",
                         "trend": "up"}],
        }  # fmt: skip

    return f


@pytest.fixture
def at_now(monkeypatch):
    class _DT(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW if tz else NOW.replace(tzinfo=None)

    monkeypatch.setattr(ap, "datetime", _DT)
    import engine.common.trading.trail as trail

    monkeypatch.setattr(trail, "datetime", _DT)


async def test_takes_an_idea_runs_it_to_target_and_journals_it(pg_pool, bus, monkeypatch, at_now):
    await world(pg_pool)
    await pg_pool.execute("UPDATE autopilot_books SET mode = 'off' WHERE symbol = 'XAUTUSD'")
    monkeypatch.setattr(ap, "ob_signals", fake_signals())
    agent = AutopilotAgent(pg_pool, bus)
    what = await agent.consider(
        dict(await pg_pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = 'BTCUSD'")),
        NOW.timestamp(),
    )
    assert what.startswith("opened BUY"), what
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'autopilot'")
    ctx, plan = jsonx.loads(t["context"]), jsonx.loads(t["plan"])
    assert ctx["setup"] == "idea" and ctx["session"] == "London" and ctx["trend_4h"] == "up"
    assert plan["stop"] == 99_500.0 and plan["stop_method"] == "structure"
    assert t["runner_managed"] and t["size"] == 10  # $5 / (500 points x 0.001)
    # the same setup is never taken twice
    again = await agent.consider(dict(await pg_pool.fetchrow(
        "SELECT * FROM autopilot_books WHERE symbol = 'BTCUSD'")), NOW.timestamp())  # fmt: skip
    assert again.startswith("trade open")
    # price runs up: break-even, trailing, then the 3R target
    entry = float(t["entry"])
    up = [("BTCUSD", NOW + timedelta(minutes=i), entry + i * 100, entry + i * 100 + 60,
           entry + i * 100 - 60, entry + i * 100 + 50) for i in range(1, 20)]  # fmt: skip
    await candles(pg_pool, up)

    class _Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW + timedelta(minutes=30)

    monkeypatch.setattr(ap, "datetime", _Later)
    closed = await agent.manage()
    assert closed and closed[0]["reason"] == "tp"
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", t["id"])
    assert t["exit_reason"] == "tp" and t["result"] == "tp" and float(t["r_mult"]) > 2.5
    assert float(t["mfe_r"]) >= 3 and {e["e"] for e in jsonx.loads(t["events"])} >= {"be"}
    log = [jsonx.loads(x) for x in await bus.redis.lrange(f"{bus.prefix}autopilot:log:BTCUSD",
                                                            0, -1)]  # fmt: skip
    assert any("take-profit" in x["text"] for x in log)
    assert any(x["text"].startswith("opened BUY") for x in log)
    assert t["lesson"].startswith("Worked") and any("Worked" in x["text"] for x in log)


async def test_skips_a_chase_and_a_side_in_cooldown(pg_pool, bus, monkeypatch, at_now):
    await world(pg_pool)
    await pg_pool.execute("UPDATE autopilot_books SET mode = 'off' WHERE symbol = 'XAUTUSD'")
    book = dict(await pg_pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = 'BTCUSD'"))
    agent = AutopilotAgent(pg_pool, bus)
    # price (99,975) is 175 from the signal's 99,800: over 0.15 ATR (15), don't chase
    monkeypatch.setattr(ap, "ob_signals", fake_signals(entry=99_800.0, stop=99_300.0))
    what = await agent.consider(book, NOW.timestamp())
    assert "chasing" in what, what
    # three losing BTC longs in the last hours (any strategy): longs cool down
    for i in range(3):
        await pg_pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd)"
            " VALUES ('paper','ob_zones_7m','BTCUSD','buy',10,50000,49700,50600,5,$1,$2,$2,"
            " 'sl',-5)",
            f"x{i}",
            NOW - timedelta(hours=3 - i),
        )
    monkeypatch.setattr(ap, "ob_signals", fake_signals())
    what = await agent.consider(book, NOW.timestamp())
    assert "side cooldown" in what, what
    blk = await pg_pool.fetchrow("SELECT * FROM entry_blocks")  # logged to score it later
    assert blk["strategy"] == "autopilot" and blk["guard"] == "side cooldown"
    assert not await pg_pool.fetchval("SELECT 1 FROM bot_trades WHERE strategy = 'autopilot'")
    # the backtest lab proved retests lose on BTC (both halves): the autopilot skips them
    await pg_pool.execute("DELETE FROM bot_trades")
    row = {
        "strategy": "missed_retest",
        "label": "Missed: retest (2R)",
        "symbol": "BTCUSD",
        "trades": 335,
        "avg_r": -0.26,
        "h1": -0.32,
        "h2": -0.19,
        "verdict": "losing",
    }
    await pg_pool.execute(
        "INSERT INTO jarvis_backtests (created_by, source, days, symbols, status, finished_at,"
        " rows) VALUES ('owner', 'delta', 365, '{BTCUSD}', 'done', $1, $2::jsonb)",
        NOW - timedelta(hours=1), jsonx.dumps([row]).decode(),
    )  # fmt: skip
    monkeypatch.setattr(ap, "ob_signals", fake_signals(status="retest"))
    what = await agent.consider(book, NOW.timestamp())
    assert "lab verdict: Missed: retest (2R) lost on BTCUSD" in what, what


async def test_follows_the_trend_and_reacts_when_it_turns(pg_pool, bus, monkeypatch, at_now):
    await world(pg_pool)
    agent = AutopilotAgent(pg_pool, bus)
    q = "SELECT * FROM autopilot_books WHERE symbol = 'BTCUSD'"
    # a long idea in a down trend, or with no clear trend, is not taken
    monkeypatch.setattr(ap, "ob_signals", fake_signals(trend="down"))
    assert "against the 4h down trend" in await agent.consider(
        dict(await pg_pool.fetchrow(q)), NOW.timestamp()
    )
    monkeypatch.setattr(ap, "ob_signals", fake_signals(trend="none"))
    assert "no clear 4h trend" in await agent.consider(
        dict(await pg_pool.fetchrow(q)), NOW.timestamp()
    )
    # the trend change is announced to the owner
    kinds = [(k, d) for _, k, d in await bus.read(ALERTS)]
    assert any(k == "autopilot.trend" and d["trend"] == "none" for k, d in kinds), kinds
    # with the trend it opens; then the trend turns while the trade is in profit: stop locked
    monkeypatch.setattr(ap, "ob_signals", fake_signals())
    assert (await agent.consider(dict(await pg_pool.fetchrow(q)), NOW.timestamp())).startswith(
        "opened BUY"
    )
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'autopilot'")
    entry = float(t["entry"])
    up = ("BTCUSD", NOW + timedelta(minutes=1), entry, entry + 1000, entry, entry + 1000)
    await candles(pg_pool, [up, ("BTCUSD", NOW + timedelta(minutes=2), *up[2:])])
    monkeypatch.setattr(ap, "ob_signals", fake_signals(trend="down"))
    said = await agent.consider(dict(await pg_pool.fetchrow(q)), NOW.timestamp())
    assert said == f"4h trend turned: stop moved to {entry + 500:g} to lock profit", said
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", t["id"])
    live = jsonx.loads(t["events"])
    assert live[-1]["e"] == "trend" and t["closed_at"] is None
    # price falls back below the entry with the trend still down: cut as invalidated
    dip = ("BTCUSD", NOW + timedelta(minutes=3), entry, entry, entry - 200, entry - 200)
    await candles(pg_pool, [dip, ("BTCUSD", NOW + timedelta(minutes=4), *dip[2:])])
    said = await agent.consider(dict(await pg_pool.fetchrow(q)), NOW.timestamp())
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", t["id"])
    assert t["closed_at"] is not None, said
    assert t["exit_reason"] == "invalidated" and "trend turned" in t["lesson"]


async def test_caps_streak_pause_playbook_and_gold_hours(pg_pool, bus, monkeypatch, at_now):
    await world(pg_pool)
    agent = AutopilotAgent(pg_pool, bus)
    book = dict(await pg_pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = 'BTCUSD'"))
    # a setup type the playbook turned off is skipped, with the reason
    await pg_pool.execute(
        "INSERT INTO autopilot_playbook (symbol, setup, state, reason) VALUES"
        " ('BTCUSD', 'reversal', 'off', 'loses -0.40R a trade over 25 trades')"
    )
    monkeypatch.setattr(ap, "ob_signals", fake_signals(status="reversal"))
    assert "loses -0.40R" in await agent.consider(book, NOW.timestamp())
    # a setup held off (by Jarvis) is skipped while the hold lasts, whatever the playbook says
    await pg_pool.execute(
        "UPDATE autopilot_playbook SET state = 'on', hold_until = $1,"
        " hold_reason = 'Jarvis: 3 stops at the open' WHERE setup = 'reversal'",
        NOW + timedelta(hours=2),
    )
    assert "held off (Jarvis: 3 stops" in await agent.consider(book, NOW.timestamp())
    await pg_pool.execute(
        "UPDATE autopilot_playbook SET state = 'off', hold_until = $1 WHERE setup = 'reversal'",
        NOW - timedelta(minutes=1),
    )
    assert "loses -0.40R" in await agent.consider(book, NOW.timestamp())  # expired hold
    # 4 losses in a row pause the book for 12 h
    for i in range(4):
        await pg_pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd, r_mult)"
            " VALUES ('paper','autopilot','BTCUSD','buy',1,100,99,103,5,$1,$2,$2,'sl',-5,-1)",
            f"x{i}",
            NOW - timedelta(hours=5 - i),
        )
    await agent._streak("BTCUSD")
    book = dict(await pg_pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = 'BTCUSD'"))
    assert book["paused_until"] > NOW and "4 losses in a row" in book["pause_reason"]
    assert (await agent.blocked(book, NOW) or "").startswith("paused")
    # -4R today is past the 3R daily loss cap
    await pg_pool.execute("UPDATE autopilot_books SET paused_until = NULL")
    book["paused_until"] = None
    assert "daily loss reached" in (await agent.blocked(book, NOW) or "")
    # gold: no new trade on Saturday
    gold = dict(await pg_pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = 'XAUTUSD'"))
    sat = datetime(2026, 12, 19, 12, tzinfo=UTC)
    assert "weekend" in (await agent.blocked(gold, sat) or "")


async def test_review_writes_playbook_exits_and_readiness(pg_pool):
    from engine.autopilot.review import review

    for i in range(25):
        await pg_pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd, r_mult,"
            " context) VALUES ('paper','autopilot','BTCUSD','buy',1,100,99,103,5,$1,"
            " now() - make_interval(hours => $2), now() - make_interval(hours => $2),"
            " 'tp', 10, $3, $4::jsonb)",
            f"r{i}",
            30 - i,
            2.0 if i % 2 else -1.0,
            '{"setup": "idea"}',
        )
    rep = await review(pg_pool, "BTCUSD")
    assert rep["playbook"]["idea"]["state"] == "on" and rep["record"]["trades"] == 25
    assert not rep["ready"]["ready"]  # 25 of 50 trades
    row = await pg_pool.fetchrow("SELECT * FROM autopilot_playbook WHERE setup = 'idea'")
    assert row["state"] == "on" and row["trades"] == 25
    book = await pg_pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = 'BTCUSD'")
    assert jsonx.loads(book["ready"])["trades"] == 25 and book["exits"] is not None
    assert await pg_pool.fetchval("SELECT count(*) FROM autopilot_reviews") == 1

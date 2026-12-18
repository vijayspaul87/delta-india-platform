"""Pullback setups in the autopilot: with-trend setups come first, a counter-trend pullback
waits for a paying history replay and then aims at the next level, a counter-trend trade is not
cut for being against the trend it was taken against, key levels are rebuilt from the stored
candles, and the nightly review stores the replay next to the playbook."""

import engine.agents.autopilot as ap
from engine.agents.autopilot import AutopilotAgent, history_says_no, pick_signal
from engine.autopilot import levels
from engine.autopilot.review import review
from engine.common import jsonx
from engine.tests.integration.test_autopilot_agent import (  # noqa: F401 (at_now fixture)
    NOW,
    at_now,
    fake_signals,
    world,
)

Q = "SELECT * FROM autopilot_books WHERE symbol = 'BTCUSD'"
T = int(NOW.timestamp()) - 900


def sig(status, side, stop, **kw):
    return {"time": T, "close_time": T + 900, "side": side, "entry": 100_000.0, "stop": stop,
            "status": status, "trend": "up", "why": f"{status} test", "level": 99_600.0,
            "depth_atr": 2.1, "retrace_pct": 48, **kw}  # fmt: skip


def test_with_trend_signals_come_first():
    a = sig("countertrend", "sell", 100_400.0)
    b = {**sig("pullback", "buy", 99_500.0), "time": T - 60}
    assert pick_signal([a, b], T + 900, 7) is b  # older but with the trend
    assert pick_signal([a], T + 900, 7) is a


def test_history_gate_in_words():
    pb = {"state": "learning", "hist_trades": 0, "hist_avg_r": None}
    assert "wait for the nightly replay" in history_says_no("countertrend", pb, False)
    pb = {"state": "learning", "hist_trades": 25, "hist_avg_r": -0.1}
    assert "not proven" in history_says_no("countertrend", pb, False)
    assert history_says_no("countertrend", {**pb, "hist_avg_r": 0.3}, False) is None
    assert history_says_no("pullback", None, False) is None  # learning in paper: fine
    assert "loses" in history_says_no("pullback", {**pb, "hist_trades": 40}, False)
    assert "proven" in history_says_no("pullback", None, True)  # live: not without evidence
    assert history_says_no("pullback", {"state": "on", "hist_trades": 0,
                                        "hist_avg_r": None}, True) is None  # fmt: skip


async def test_pullback_setups_in_the_agent(pg_pool, bus, monkeypatch, at_now):  # noqa: F811
    await world(pg_pool)
    await pg_pool.execute("UPDATE autopilot_books SET mode = 'off' WHERE symbol = 'XAUTUSD'")
    monkeypatch.setattr(ap, "ob_signals", fake_signals(status="none"))  # no zone ideas
    agent = AutopilotAgent(pg_pool, bus)
    calls = []

    def fake_now(one, trend, lv, tp_r=3.0, last=2):
        calls.append((len(one), trend, len(lv)))
        return [sig("countertrend", "sell", 100_400.0, tp_r=1.8)]

    monkeypatch.setattr(ap.pullback, "signals_now", fake_now)
    # the counter-trend pullback waits for the replay of past prices
    said = await agent.consider(dict(await pg_pool.fetchrow(Q)), NOW.timestamp())
    assert "wait for the nightly replay" in said, said
    assert calls and calls[0][1] == "up"
    # key levels rebuilt from the stored candles (12 h: too short for levels yet), and the
    # attempt is not repeated every cycle
    assert "BTCUSD" in agent._lv_try and calls[0][2] == 0
    # the replay pays: taken, with the target at the next level (1.8R, not the book's 3R)
    await pg_pool.execute(
        "INSERT INTO autopilot_playbook (symbol, setup, state, reason, hist_trades, hist_avg_r)"
        " VALUES ('BTCUSD', 'countertrend', 'learning', 'collecting', 32, 0.35)"
    )
    agent._pb.clear()
    said = await agent.consider(dict(await pg_pool.fetchrow(Q)), NOW.timestamp())
    assert said.startswith("opened SELL"), said
    assert "Counter-trend pullback" in said and "1.8R" in said
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'autopilot'")
    ctx = jsonx.loads(t["context"])
    assert ctx["setup"] == "countertrend" and ctx["level"] == 99_600.0
    assert ctx["pullback"] == {"depth_atr": 2.1, "retrace_pct": 48}
    # it is against the up trend by design: not cut for that while the trend is unchanged
    said = await agent.consider(dict(await pg_pool.fetchrow(Q)), NOW.timestamp())
    assert said == "counter-trend trade open: run by its stop and target", said


async def test_levels_rebuilt_and_replay_stored_by_the_review(pg_pool, bus):
    await world(pg_pool)
    rep = await review(pg_pool, "BTCUSD")
    assert set(rep["history"]) == {"pullback", "countertrend"}
    assert rep["levels"]["count"] >= 0
    rows = await pg_pool.fetch(
        "SELECT setup, state, hist_trades, hist_days FROM autopilot_playbook"
        " WHERE symbol = 'BTCUSD' ORDER BY setup"
    )
    got = {r["setup"]: r for r in rows}
    assert got["pullback"]["state"] == "learning" and got["pullback"]["hist_days"] == 90
    assert got["countertrend"]["hist_trades"] == 0  # 12 h of candles: no 4h trend yet
    assert await levels.age_h(pg_pool, "BTCUSD") is not None or rep["levels"]["count"] == 0

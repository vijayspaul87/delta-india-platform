"""The daily paper tuner on a database: only paper_params changes, once a day, with a log; undo
puts the settings back; Jarvis sees it and can undo it."""

import asyncio
import json
from datetime import UTC, datetime, timedelta

import pytest

from engine.agents.setups import SetupsAgent
from engine.analysis import papertuner as P
from engine.analysis import tuneup
from engine.jarvis import changes as CH
from engine.jarvis import tools as T
from engine.strategies.ta import Bar

LIVE = {"trail_atr": 10.0, "risk_pct": 0.5}
PAPER = {"trail_atr": 12.0, "risk_pct": 0.25}


def tuned(one_min, p, start):
    """A tighter trail always wins, by 2 ATR a day; tested on the settings given."""
    base = {"all": {"trades": 40, "avg_r": 0.2, "max_dd_pct": 4.0}, "first": 0.1, "second": 0.3}
    tried = [
        {"knob": "trail_atr", "from": p.trail_atr, "to": p.trail_atr - 2, "gain": 0.15,
         "trades": 42, "avg_r": 0.35, "first": 0.2, "second": 0.5, "max_dd_pct": 4.5}
    ]  # fmt: skip
    return {"base": base, "tried": tried, "best": None}


@pytest.fixture
async def pool(pg_pool, monkeypatch):
    async def history(pool, symbol, since, *, mark):
        return [
            Bar(int(since.timestamp()), 1, 1, 1, 1, 1),
            Bar(int(since.timestamp()) + 60, 1, 1, 1, 1, 1),
        ]

    monkeypatch.setattr(tuneup, "load_1m", history)

    async def older(pool, symbol, p, until, now):  # the same winner on older prices
        def run(q):
            a = round(1 - q.trail_atr / 20, 3)
            return {"all": {"trades": 50, "avg_r": a, "max_dd_pct": 4.0}, "first": a, "second": a}

        return run, 500

    monkeypatch.setattr(tuneup, "load_older", older)
    monkeypatch.setattr(tuneup, "tune", tuned)
    await pg_pool.execute("UPDATE strategies SET state = 'research'")
    await pg_pool.execute(
        "UPDATE strategies SET params = $1::jsonb, paper_params = $2::jsonb, state = CASE name"
        " WHEN 'ob_bands' THEN 'paper' ELSE 'live' END WHERE name IN ('ob_bands', 'ob_zones_7m')",
        json.dumps(LIVE), json.dumps(PAPER),
    )  # fmt: skip
    return pg_pool


async def settings(pool, name="ob_bands"):
    r = await pool.fetchrow("SELECT params, paper_params FROM strategies WHERE name = $1", name)
    return json.loads(r["params"]), json.loads(r["paper_params"])


async def test_a_change_touches_paper_params_only_and_undo_restores_it(pool):
    now = datetime.now(UTC)
    (r,) = await P.daily(pool, now)  # the live strategy is not even looked at
    assert (r["strategy"], r["verdict"]) == ("ob_bands", "changed")
    assert await settings(pool) == (LIVE, PAPER | {"trail_atr": 10.0})
    assert await settings(pool, "ob_zones_7m") == (LIVE, PAPER)

    assert await P.daily(pool, now) is None  # the day's pass is done
    again = await P.tune_one(pool, "ob_bands", now)
    assert again["note"] == "already changed today"
    assert await pool.fetchval("SELECT count(*) FROM paper_tuning_log") == 1

    (c,) = await P.changes(pool)
    assert (c["before"], c["after"]) == (PAPER, PAPER | {"trail_atr": 10.0})
    assert (
        c["evidence"]["title"] == "OB bands (vj_bayes_ob): trailing stop (ATR) 12 -> 10"
        and c["can_undo"]
    )
    ok, text = await P.undo(pool, c["id"], "user:x")
    assert ok and "paper settings only" in text
    assert await settings(pool) == (LIVE, PAPER)
    assert (await P.undo(pool, c["id"], "user:x"))[0] is False  # once
    (c,) = await P.changes(pool)
    assert c["undone"] and c["undone_by"] == "user:x" and not c["can_undo"]

    # the undone change is not made again the next night
    (r,) = await P.daily(pool, now + timedelta(days=1))
    assert r["verdict"] == "keep" and await settings(pool) == (LIVE, PAPER)


async def test_undo_only_the_newest_and_never_over_a_later_change(pool):
    now = datetime.now(UTC) - timedelta(days=2)
    await P.daily(pool, now)
    await P.daily(pool, now + timedelta(days=1))
    new, old = await P.changes(pool)
    assert new["can_undo"] and not old["can_undo"]
    ok, text = await P.undo(pool, old["id"], "x")
    assert not ok and "undo the newer change first" in text
    assert (await P.undo(pool, new["id"], "x"))[0] and (await P.undo(pool, old["id"], "x"))[0]
    assert await settings(pool) == (LIVE, PAPER)


async def test_a_strategy_that_left_paper_meanwhile_is_left_alone(pool, monkeypatch):
    real = P._banned

    async def went_live(p, name, now):
        await p.execute("UPDATE strategies SET state = 'live' WHERE name = $1", name)
        return await real(p, name, now)

    monkeypatch.setattr(P, "_banned", went_live)
    (r,) = await P.daily(pool)
    assert r["verdict"] == "keep" and "left alone" in r["note"]
    assert await settings(pool) == (LIVE, PAPER)
    assert await pool.fetchval("SELECT count(*) FROM paper_tuning_log") == 0


async def test_no_paper_settings_yet_start_from_the_live_ones(pool):
    await pool.execute("UPDATE strategies SET paper_params = '{}'::jsonb")
    await P.daily(pool)
    assert await settings(pool) == (LIVE, LIVE | {"trail_atr": 8.0})
    (c,) = await P.changes(pool)
    assert (await P.undo(pool, c["id"], "x"))[0]
    assert await settings(pool) == (LIVE, {})


async def test_jarvis_reads_and_undoes_a_paper_change(pool, bus):
    await P.daily(pool)
    (ch,) = await P.changes(pool)
    c = T.Ctx(pool, bus, None)
    _, said, ok = await T.run_tool(c, "paper_changes", {})
    assert ok and f"#{ch['id']}" in said and "+0.35R per trade vs +0.20R now" in said
    assert "Last pass" in said and "OB bands (vj_bayes_ob): changed" in said
    tier, said, ok = await T.run_tool(c, "paper_undo", {"id": ch["id"]})
    assert tier == "paper" and said.startswith("Refused")  # no reason given
    _, said, _ = await T.run_tool(c, "paper_undo", {"id": ch["id"], "reason": "worse since"})
    assert said.startswith("Undone: OB bands (vj_bayes_ob)") and await settings(pool) == (
        LIVE,
        PAPER,
    )
    # the owner takes Jarvis's undo back: no step-up (paper), the tuned settings again
    row = await pool.fetchrow("SELECT * FROM jarvis_changes WHERE tool = 'paper_undo'")
    assert await CH.adds_risk(pool, row) is None
    assert (await CH.undo(pool, row["id"], "user:x"))[0]
    assert await settings(pool) == (LIVE, PAPER | {"trail_atr": 10.0})


async def test_the_agent_runs_it_once_a_day_after_its_hour(pool, bus):
    a = SetupsAgent(pool, bus, ["BTCUSD"], "http://x")
    early = datetime.now(UTC).replace(hour=P.AT_UTC[0], minute=P.AT_UTC[1] - 1)
    await a._maybe_papertune(early)
    assert a._tuning is None
    late = early + timedelta(minutes=1)
    a._tuning = asyncio.create_task(asyncio.sleep(30))  # the weekly tune-up is running
    busy = a._tuning
    await a._maybe_papertune(late)
    assert a._tuning is busy
    busy.cancel()
    a._tuning = None
    await a._maybe_papertune(late)
    await a._tuning
    assert await pool.fetchval("SELECT status FROM paper_tuning_runs") == "done"
    a._tuning = None
    await a._maybe_papertune(late)
    assert a._tuning is None


def old_prices(avg, trades=50, dd=4.0, days=500):
    """load_older: `avg`: trail -> average R on the older prices."""

    async def older(pool, symbol, p, until, now):
        def run(q):
            a = avg[q.trail_atr]
            return {"all": {"trades": trades, "avg_r": a, "max_dd_pct": dd if a > 0.2 else 4.0},
                    "first": a, "second": a}  # fmt: skip

        return (run if days >= tuneup.MIN_DAYS else None), days

    return older


@pytest.mark.parametrize(
    ("older", "verdict", "why"),
    [
        (old_prices({12.0: 0.2, 10.0: 0.1}), "keep", "did not clearly help on the 500 days before"),
        (old_prices({12.0: 0.2, 10.0: 0.21}), "keep", "(+0.21R vs +0.20R now, 50 trades)"),
        (old_prices({12.0: 0.2, 10.0: 0.5}, trades=20), "keep", "too few trades on the 500 days"),
        (old_prices({12.0: 0.2, 10.0: 0.5}, dd=9.0), "keep", "drawdown was much deeper"),
        (old_prices({}, days=20), "no_data", "server.sh history 770"),
    ],
)
async def test_a_winner_that_fails_on_older_prices_is_not_taken(
    pool, monkeypatch, older, verdict, why
):
    monkeypatch.setattr(tuneup, "load_older", older)
    (r,) = await P.daily(pool)
    assert r["verdict"] == verdict and why in r["note"] and "not taken" in r["note"]
    assert await settings(pool) == (LIVE, PAPER)
    assert r["note"] in P.changes_text([], await P.last_run(pool), [])  # Jarvis can say why


async def test_the_next_best_is_taken_when_the_best_fails_on_older_prices(pool, monkeypatch):
    def two(one_min, p, start):
        res = tuned(one_min, p, start)
        t = res["tried"][0]
        return res | {"tried": [t | {"to": 6.0, "gain": 0.4}, t | {"to": 8.0}]}

    monkeypatch.setattr(tuneup, "tune", two)
    monkeypatch.setattr(tuneup, "load_older", old_prices({12.0: 0.2, 6.0: -0.3, 8.0: 0.3}))
    await P.daily(pool)
    assert (await settings(pool))[1]["trail_atr"] == 8.0
    (c,) = await P.changes(pool)
    assert "It also held on the 500 days before: +0.30R vs +0.20R now" in c["evidence"]["why"]


async def test_older_candles_come_from_before_the_window(pg_pool):
    """The real loader: only candles before the window tested, merged into the strategy's bars."""
    from engine.strategies.mtf import MtfParams

    now = datetime(2026, 6, 1, tzinfo=UTC)
    until = now - timedelta(days=100)
    for since, step, n in ((until - timedelta(days=110), 30, 48 * 110), (until, 30, 48 * 5)):
        await pg_pool.execute(
            "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
            " source) SELECT 'BTCUSD', '1m', $1::timestamptz + make_interval(mins => i * $2),"
            " 100, 101, 99, 100, 1, false, 'rest' FROM generate_series(0, $3 - 1) i",
            since, step, n,
        )  # fmt: skip
    p = MtfParams.from_params({"symbol": "BTCUSD"})
    end = int(until.timestamp())
    run, days = await tuneup.load_older(pg_pool, "BTCUSD", p, end, now)
    assert run is not None and days == 110 - tuneup.WARM_DAYS
    first, bars = await tuneup.load_resampled(
        pg_pool, "BTCUSD", until - timedelta(days=200), until, [30, 240]
    )
    assert first == int((until - timedelta(days=110)).timestamp())
    assert len(bars[30]) == 48 * 110 and len(bars[240]) == 6 * 110
    assert max(b.time for b in bars[30]) < end
    assert (await tuneup.load_older(pg_pool, "XAUTUSD", p, end, now)) == (None, 0)

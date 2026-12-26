"""Copy to live: a card only when the paper settings proved themselves on paper trades AND in the
backtest against the live ones; live settings never change by themselves."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from engine.analysis import papertolive as L
from engine.analysis import tuneup
from engine.jarvis import tools as T
from engine.strategies.ta import Bar

LIVE = {"trail_atr": 10.0, "risk_pct": 0.5, "max_contracts": 5}
PAPER = {"trail_atr": 8.0, "risk_pct": 1.5, "max_contracts": 900}


def measured(avg):
    """`avg`: trail -> average R."""

    def one(one_min, p, start):
        a = avg[p.trail_atr]
        return {"all": {"trades": 40, "avg_r": a, "max_dd_pct": 4.0}, "first": a, "second": a}

    return one


@pytest.fixture
async def pool(pg_pool, monkeypatch):
    async def history(pool, symbol, since, *, mark):
        t = int(since.timestamp())
        return [Bar(t, 1, 1, 1, 1, 1), Bar(t + 60, 1, 1, 1, 1, 1)]

    monkeypatch.setattr(tuneup, "load_1m", history)

    async def older(pool, symbol, p, until, now):  # the same winner on older prices
        def run(q):
            a = round(1 - q.trail_atr / 20, 3)
            return {"all": {"trades": 50, "avg_r": a, "max_dd_pct": 4.0}, "first": a, "second": a}

        return run, 500

    monkeypatch.setattr(tuneup, "load_older", older)
    monkeypatch.setattr(tuneup, "measure", measured({10.0: 0.2, 8.0: 0.4}))
    await pg_pool.execute("DELETE FROM bot_trades")
    await pg_pool.execute("DELETE FROM jarvis_proposals")
    await pg_pool.execute("UPDATE strategies SET state = 'research'")
    await pg_pool.execute(
        "UPDATE strategies SET params = $1::jsonb, paper_params = $2::jsonb, state = 'paper',"
        " paper_updated_at = now() - interval '30 days' WHERE name = 'ob_bands'",
        json.dumps(LIVE), json.dumps(PAPER),
    )  # fmt: skip
    return pg_pool


async def trades(pool, n, r, days_ago=5, mode="paper"):
    at = datetime.now(UTC) - timedelta(days=days_ago)
    for i in range(n):
        await pool.execute(
            "INSERT INTO bot_trades (setup_id, strategy, symbol, side, mode, size, entry,"
            " stop_loss, take_profit, opened_at, closed_at, r_mult, risk_usd) VALUES"
            " ($1, 'ob_bands', 'BTCUSD', 'buy', $2, 1, 100, 99, 102, $3, $3, $4, 1)",
            f"t{mode}{days_ago}{r}{i}", mode, at + timedelta(seconds=i), r,
        )  # fmt: skip


async def note(pool):
    (x,) = await L.propose(pool)
    assert await pool.fetchval("SELECT count(*) FROM jarvis_proposals") == (
        1 if x["proposal"] else 0
    )
    return x["note"]


async def test_not_before_enough_paper_trades_that_made_money(pool):
    assert await note(pool) == f"0 of {L.PROOF_TRADES} paper trades since the last change"
    await trades(pool, L.PROOF_TRADES, 1, days_ago=40)  # with the settings from before
    await trades(pool, L.PROOF_TRADES, 1, mode="live")
    assert (await note(pool)).startswith("0 of")
    await trades(pool, L.PROOF_TRADES, -0.5)
    assert "not proven" in await note(pool)


async def test_a_proven_setting_is_a_card_and_live_stays(pool):
    await trades(pool, L.PROOF_TRADES, 0.6)
    assert await note(pool) == "proven: card sent"
    card = await pool.fetchrow("SELECT * FROM jarvis_proposals")
    # the owner's risk % and contract cap are never part of it
    assert card["kind"] == "strategy_params" and json.loads(card["args"]) == {"trail_atr": 8.0}
    assert card["title"] == "Copy to live: OB bands (vj_bayes_ob): trailing stop (ATR) 10 -> 8"
    assert "10 trades since" in card["why"] and "+0.60R each after fees" in card["why"]
    assert "+0.40R per trade vs +0.20R with the live settings" in card["why"]
    assert "It also held on the 500 days before: +0.60R vs +0.50R now" in card["why"]
    live = await pool.fetchval("SELECT params FROM strategies WHERE name = 'ob_bands'")
    assert json.loads(live) == LIVE
    (x,) = await L.propose(pool)
    assert x["proposal"] is None and "waiting" in x["note"]  # one card, not one a night

    # rejected: not asked again for a while, then it may be
    await pool.execute("UPDATE jarvis_proposals SET status = 'rejected', decided_at = now()")
    (x,) = await L.propose(pool)
    assert x["note"] == "you rejected this lately"
    await pool.execute("UPDATE jarvis_proposals SET decided_at = now() - interval '31 days'")
    (x,) = await L.propose(pool)
    assert x["proposal"]


async def test_good_paper_trades_are_not_enough_alone(pool, monkeypatch):
    await trades(pool, L.PROOF_TRADES, 2)
    monkeypatch.setattr(tuneup, "measure", measured({10.0: 0.2, 8.0: 0.21}))
    assert "does not clearly beat live" in await note(pool)


async def test_no_card_when_it_loses_on_older_prices(pool, monkeypatch):
    async def older(pool, symbol, p, until, now):
        def run(q):
            r = -0.1 if q.trail_atr == 8.0 else 0.1
            return {"all": {"trades": 50, "avg_r": r, "max_dd_pct": 4.0}, "first": r, "second": r}

        return run, 500

    monkeypatch.setattr(tuneup, "load_older", older)
    await trades(pool, L.PROOF_TRADES, 0.6)
    assert "did not clearly help on the 500 days before" in await note(pool)


async def test_nothing_to_copy(pool):
    for sql in (
        "UPDATE strategies SET paper_params = '{}'::jsonb",  # paper trades on the live ones
        "UPDATE strategies SET paper_params = params || '{\"risk_pct\": 2}'::jsonb",  # size only
        "UPDATE strategies SET state = 'live', paper_params = '{\"trail_atr\": 8}'::jsonb",
    ):
        await pool.execute(sql + " WHERE name = 'ob_bands'")
        assert await L.propose(pool) == []


async def test_jarvis_says_how_far_it_is(pool, bus):
    await trades(pool, 4, 0.5)
    _, said, ok = await T.run_tool(T.Ctx(pool, bus, None), "paper_changes", {})
    assert (
        ok
        and "OB bands (vj_bayes_ob): trailing stop (ATR) 10 -> 8. 4 of 10 paper trades since"
        in said
    )

"""The weekly tune-up end to end: a strategy's winning variant becomes a Jarvis card, approved
through the Strategies route (step-up once the strategy trades); an alert kind that has not
worked is doubted on its own (undo from the Jarvis screen), and trusting it again is a card;
Jarvis reads it all."""

from datetime import UTC, datetime, timedelta

from engine.analysis import tuneup
from engine.common import jsonx
from engine.common.trading.streams import ALERTS
from engine.jarvis import tools as T
from engine.strategies.ta import Bar


def win(p):  # OB bands' settings now: a tighter trail wins; the others keep theirs
    base = {"all": {"trades": 40, "avg_r": 0.2, "max_dd_pct": 5.0}, "first": 0.1, "second": 0.3}
    best = None
    if p.ltf_minutes == 15:
        best = {"knob": "trail_atr", "from": p.trail_atr, "to": 8.0, "gain": 0.15, "ok": True,
                "trades": 42, "avg_r": 0.35, "first": 0.2, "second": 0.5,
                "max_dd_pct": 4.5}  # fmt: skip
    return {"base": base, "tried": [best] if best else [], "best": best}


async def test_tuneup_cards_and_alert_trust(api, monkeypatch):
    await api.create_user()
    await api.login()
    pool, bus = api.pool, api.app.state.core.bus
    now = datetime.now(UTC)

    async def history(pool, symbol, since, *, mark):
        t = int((now - timedelta(days=250)).timestamp())
        return [Bar(t, 1, 1, 1, 1, 1), Bar(int(now.timestamp()) - 60, 1, 1, 1, 1, 1)]

    monkeypatch.setattr(tuneup, "load_1m", history)

    async def older(pool, symbol, p, until, now):  # the same winner on older prices
        def run(q):
            a = round(1 - q.trail_atr / 20, 3)
            return {"all": {"trades": 50, "avg_r": a, "max_dd_pct": 4.0}, "first": a, "second": a}

        return run, 500

    monkeypatch.setattr(tuneup, "load_older", older)
    monkeypatch.setattr(tuneup, "tune", lambda one, p, start: win(p))
    await pool.execute(
        "UPDATE strategies SET state = 'live', paused = false WHERE name = 'ob_zones_7m'"
    )
    text = await tuneup.weekly(pool, bus)
    assert "lost on older prices" not in text  # it made money there
    await api.pool.execute("UPDATE strategies SET state = 'paper' WHERE name = 'ob_zones_7m'")
    row = next(s for s in (await api.c.get("/strategies")).json() if s["name"] == "ob_zones_7m")
    assert row["older"]["verdict"] == "held" and row["older"]["older"]["days"] == 500
    assert not row["older"]["stale"] and not row["older"]["real_money"]
    assert "💡 OB bands (vj_bayes_ob): Last 180 days: +0.35R per trade vs +0.20R now" in text
    assert "✅ OB zones (3m, trailing): no setting beat the current ones" in text
    [card] = await pool.fetch("SELECT * FROM jarvis_proposals WHERE kind = 'strategy_params'")
    assert card["symbol"] == "ob_bands" and jsonx.loads(card["args"]) == {"trail_atr": 8.0}
    assert card["title"] == "Tune OB bands (vj_bayes_ob): trailing stop (ATR) 10 -> 8"
    kinds = [k for _, k, _ in await bus.read(ALERTS)]
    assert "jarvis.proposal" in kinds and "tuneup.weekly" in kinds
    assert await pool.fetchval("SELECT count(*) FROM strategy_tuneups") == 2
    await tuneup.weekly(pool, bus)  # next week, still pending: one card, not two
    assert await pool.fetchval("SELECT count(*) FROM jarvis_proposals") == 1

    # the strategy paper-trades: approving changes a trading strategy, so it asks for the code
    await pool.execute(
        "UPDATE strategies SET state = 'paper', paused = false,"
        " params = '{\"risk_pct\": 0.5}'::jsonb WHERE name = 'ob_bands'"
    )
    await api.expire_stepup()
    r = await api.req("POST", f"/jarvis/proposals/{card['id']}/approve")
    assert r.status_code == 403
    await api.step_up()
    r = await api.req("POST", f"/jarvis/proposals/{card['id']}/approve")
    assert r.status_code == 200, r.text
    saved = jsonx.loads(
        await pool.fetchval("SELECT params FROM strategies WHERE name = 'ob_bands'")
    )
    assert saved == {"risk_pct": 0.5, "trail_atr": 8.0}  # the other settings kept

    # an alert kind that loses on a symbol: doubted there at once
    from engine.analysis import alertlearn, verdict

    async def calls(source, call, outcomes, at):
        for i, o in enumerate(outcomes):
            await pool.execute(
                "INSERT INTO market_calls (created_at, source, alert_id, symbol, call, idea_side,"
                " entry, stop, target, agree, against, frames, confidence, outcome, r,"
                " graded_at) VALUES ($1, $2, $3, 'BTCUSD', $4, 'buy', 100, 99, 102, 4, 0, 4,"
                " 'high', $5, $6, $1)",
                at + timedelta(minutes=i), source, f"{call}{i}{at.timestamp()}", call, o,
                1.8 if o == "target" else -1.1,
            )  # fmt: skip

    await calls("signal.reversal", "BUY", ["target"] * 5 + ["stop"] * 20, now - timedelta(days=3))
    assert "signal.reversal:BTCUSD alerts now say WAIT" in (await alertlearn.run(pool, bus))["note"]
    assert list(await verdict.doubts(pool)) == ["signal.reversal:BTCUSD"]
    cid = await pool.fetchval("SELECT id FROM jarvis_changes WHERE tool = 'doubt_alert_kind'")
    r = await api.req("POST", f"/jarvis/changes/{cid}/undo")
    assert r.status_code == 200 and await verdict.doubts(pool) == {}
    # the owner said no: the same old calls do not doubt it again
    assert (await alertlearn.run(pool, bus))["note"] == "no change"
    # Jarvis can doubt it too (less risk, with an undo)
    c = T.Ctx(pool, None, None)
    args = {"kind": "signal.reversal", "reason": "5 of 25 reached 2R"}
    _, said, ok = await T.run_tool(c, "doubt_alert_kind", args)
    assert ok and "now say WAIT" in said
    await pool.execute("UPDATE alert_trust SET updated_at = now() - interval '2 days'")
    # its ideas worked since the doubt: trusting it again is the owner's card
    await calls("signal.reversal", "WAIT", ["target"] * 6 + ["stop"] * 6, now - timedelta(days=1))
    await alertlearn.run(pool, bus)
    tid = await pool.fetchval("SELECT id FROM jarvis_proposals WHERE kind = 'alert_trust'")
    assert await verdict.doubts(pool)  # still doubted until approved
    r = await api.req("POST", f"/jarvis/proposals/{tid}/approve")
    assert r.status_code == 200 and await verdict.doubts(pool) == {}

    _, said, ok = await T.run_tool(c, "strategy_tuneup", {})
    assert ok and "ob_bands: proposed: Last 180 days" in said
    assert "Doubted alert kinds (calls say WAIT): none" in said

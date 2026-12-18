"""Trade journal: trades grouped from fills and explained; owner notes."""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from api.tests.test_phase5_api import BTC, add_products
from engine.common import jsonx


@pytest.fixture
async def world(api):
    await add_products(api.pool, BTC)
    await api.create_user()
    await api.login()
    await api.app.state.core.refresh_products()
    pool = api.pool
    now = datetime.now(UTC).replace(microsecond=0)
    t_open = now - timedelta(minutes=60)
    # a TradingView "long" alert -> market buy 2 with a bracket
    i1 = uuid.uuid4()
    params = {"side": "buy", "size": 2, "kind": "market",
              "bracket_stop_loss_price": "49000", "bracket_take_profit_price": "52000"}  # fmt: skip
    await pool.execute(
        "INSERT INTO order_intents (id, client_order_id, origin, action, symbol, params, status,"
        " risk_checks, created_at) VALUES ($1,'c1','webhook:tv','place','BTCUSD',$2::jsonb,"
        " 'done', $3::jsonb, $4)",
        i1,
        jsonx.dumps(params).decode(),
        jsonx.dumps([{"check": "a", "ok": True}, {"check": "b", "ok": True}]).decode(),
        t_open - timedelta(seconds=1),
    )
    await pool.execute(
        "INSERT INTO webhook_deliveries (received_at, accepted, intent_id, payload)"
        " VALUES ($1, true, $2, $3::jsonb)",
        t_open,
        i1,
        jsonx.dumps({"action": "long", "time": "2026-12-12T08:00:00Z"}).decode(),
    )
    await pool.execute(
        "INSERT INTO mark_prices (ts, symbol, price) VALUES ($1,'BTCUSD',50000)",
        t_open - timedelta(seconds=2),
    )
    orders = [
        (101, i1, "webhook:tv", "buy", "market_order", None, None),
        (102, None, "webhook:tv", "sell", "market_order", "stop_loss_order", Decimal(49000)),
        (103, None, "manual", "sell", "limit_order", None, None),
    ]
    for oid, iid, origin, side, otype, stype, spx in orders:
        await pool.execute(
            "INSERT INTO orders (id, intent_id, origin, symbol, side, order_type, stop_order_type,"
            " stop_price, size, state, raw) VALUES ($1,$2,$3,'BTCUSD',$4,$5,$6,$7,2,'closed','{}')",
            oid, iid, origin, side, otype, stype, spx,
        )  # fmt: skip
    fills = [
        ("fa", 101, "webhook:tv", "buy", 2, "50010", t_open),
        ("fb", 102, "webhook:tv", "sell", 2, "48990", now - timedelta(minutes=10)),
        ("fc", 103, "manual", "sell", 1, "50000", now - timedelta(minutes=5)),
    ]
    for fid, oid, origin, side, size, px, ts in fills:
        await pool.execute(
            "INSERT INTO fills (fill_id, order_id, origin, symbol, side, size, price, role, ts)"
            " VALUES ($1,$2,$3,'BTCUSD',$4,$5,$6,'taker',$7)",
            fid, oid, origin, side, size, Decimal(px), ts,
        )  # fmt: skip
    for i, (hi, lo) in enumerate([(50500, 50000), (50100, 48950)]):
        await pool.execute(
            "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source,"
            " closed) VALUES ('BTCUSD','1m',$1,$2,$2,$3,$3,1,'ws',true)",
            t_open + timedelta(minutes=10 * (i + 1)),
            Decimal(hi),
            Decimal(lo),
        )
    return api


async def test_journal_explains_trades(world):
    api = world
    trades = (await api.c.get("/journal")).json()
    assert [t["key"] for t in trades] == ["fc", "fa"]  # newest first
    open_short, long = trades
    assert open_short["status"] == "open" and open_short["side"] == "short"
    assert open_short["entry_source"] == "manual"
    assert "Still open" in " ".join(open_short["story"])

    assert long["status"] == "closed" and long["entry_source"] == "tradingview"
    assert long["exit_source"] == "stop_loss"
    story = " ".join(long["story"])
    assert "TradingView alert “tv” sent “long”" in story
    assert "0.020% worse than the mark" in story  # 50010 vs 50000
    assert "stop-loss at 49,000.0 triggered" in story
    assert "Bracket: stop-loss 49,000.0, take-profit 52,000.0" in story
    assert float(long["best_price"]) == 50500 and float(long["worst_price"]) == 48950
    assert float(long["pnl"]) == pytest.approx(2 * 0.001 * (48990 - 50010))
    assert float(long["fees_est"]) == pytest.approx(2 * 0.001 * (50010 + 48990) * 0.0005)
    assert float(long["r_multiple"]) == pytest.approx(float(long["net"]) / (1010 * 2 * 0.001))
    assert any("turned into a loser" in o for o in long["observations"])
    assert "Risk passed 2 checks" in long["timeline"][0]["text"]
    assert long["note"] is None


async def test_notes(world):
    api = world
    note = {"note": "chased the alert", "tags": ["FOMO", " late "], "rating": 2}
    r = await api.req("PUT", "/journal/fa/note", json=note)
    assert r.status_code == 200 and r.json()["tags"] == ["fomo", "late"]
    long = (await api.c.get("/journal")).json()[1]
    assert long["note"]["note"] == "chased the alert" and long["note"]["rating"] == 2
    assert (await api.req("PUT", "/journal/nope/note", json={"note": "x"})).status_code == 404
    assert (await api.req("PUT", "/journal/fa/note", json={"rating": 9})).status_code == 422
    assert await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'journal.note'")


async def test_paper_journal(world):
    api = world
    pool = api.pool
    now = datetime.now(UTC)
    rows = [  # mode, strategy, result, pnl, filled, closed
        ("paper", "pullback", "tp", "10", True, True),
        ("paper", "pullback", "sl", "-5", True, True),
        ("paper", "ob_zones", None, None, True, False),  # still open
        ("paper", "ob_zones", "refused", None, False, True),  # never filled: left out
        ("paper", "ob_zones", "cancelled", None, False, True),  # limit entry expired: left out
        ("live", "pullback", "tp", "10", True, True),  # live: left out
    ]
    for i, (mode, strat, res, pnl, filled, closed) in enumerate(rows):
        t = now - timedelta(hours=i + 1)
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, filled_at, closed_at, result, pnl_usd,"
            " exit_price) VALUES ($1,$2,'BTCUSD','buy',10,50000,49700,50600,5,$3,$4,$5,$6,$7,$8,"
            " $9)",
            mode, strat, f"s{i}", t, t if filled else None, t + timedelta(minutes=30) if closed
            else None, res, None if pnl is None else Decimal(pnl), Decimal(50600) if pnl else None,
        )  # fmt: skip
    r = (await api.c.get("/journal/paper?days=7")).json()
    assert [t["result"] for t in r["trades"]] == ["tp", "sl", None]
    tp, sl, op = r["trades"]
    assert tp["r_multiple"] == "2.00" and sl["r_multiple"] == "-1.00"
    assert tp["side"] == "long" and tp["duration_s"] == 1800 and tp["key"].startswith("paper:")
    assert op["status"] == "open" and op["r_multiple"] is None
    assert set(r["strategies"]) == {"pullback", "ob_zones"}
    only = (await api.c.get("/journal/paper?strategy=ob_zones")).json()["trades"]
    assert [t["status"] for t in only] == ["open"]
    # notes on a paper trade
    res = await api.req("PUT", f"/journal/{tp['key']}/note", json={"note": "clean", "rating": 5})
    assert res.status_code == 200
    again = (await api.c.get("/journal/paper")).json()["trades"][0]
    assert again["note"] == {"note": "clean", "tags": [], "rating": 5}
    assert (await api.req("PUT", "/journal/paper:999999/note", json={})).status_code == 404
    assert (await api.req("PUT", "/journal/paper:x/note", json={})).status_code == 404

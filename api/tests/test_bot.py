"""The trade book: open trades nobody runs are managed to their exit (paper on 1m candles, live by
the position), limits left waiting are filled or cancelled; /bot status and the risk per paper
trade (raising it only with the authenticator code); the idea alerts; paper sizes."""

from datetime import timedelta
from decimal import Decimal

import pytest

from api.tests.test_phase5_api import BTC, add_products
from engine.agents.setups.bot import Bot
from engine.common import jsonx
from engine.common.trading.models import Action, OrderIntent, OrderKind
from engine.common.trading.streams import ALERTS, submit_intent

URL = "/integrations/mattermost"


@pytest.fixture
def settings(settings):
    return settings.model_copy(
        update={
            "mattermost_command_token": "tok",
            "mattermost_trader": "vijay",
            "mattermost_internal_url": "http://127.0.0.1:9",
        }
    )


async def taken(api, sid="s1", *, mode="paper", limit=False, tp=50_600, intent=False):
    """An open trade as the removed pullback bot left it: 16 BTCUSD long at 50,000."""
    intent_id = None
    if intent:
        it = OrderIntent.create(
            "bot", Action.PLACE, "BTCUSD", idempotency_key=f"bot:{sid}", side="buy", size=16,
            kind=OrderKind.LIMIT if limit else OrderKind.MARKET,
            **({"limit_price": Decimal(50_000)} if limit else {}),
            bracket_stop_loss_price=Decimal(49_700), bracket_take_profit_price=Decimal(tp),
        )  # fmt: skip
        rec, _ = await submit_intent(api.pool, api.app.state.core.bus, it, actor="agent:bot")
        intent_id = rec.intent.id
    return await api.pool.fetchrow(
        "INSERT INTO bot_trades (mode, symbol, side, size, entry, stop_loss, take_profit,"
        " risk_usd, setup_id, intent_id, entry_kind, filled_at, expires_at) VALUES"
        " ($1, 'BTCUSD', 'buy', 16, 50000, 49700, $2, 4.8, $3, $4, $5,"
        " CASE WHEN $5 = 'limit' THEN NULL ELSE now() END,"
        " CASE WHEN $5 = 'limit' THEN now() + interval '15 minutes' END) RETURNING *",
        mode, tp, sid, intent_id, "limit" if limit else "market",
    )  # fmt: skip


def slash(text: str) -> dict:
    return {
        "content": f"token=tok&command=/bot&user_name=vijay&text={text}",
        "headers": {"content-type": "application/x-www-form-urlencoded"},
    }


async def test_a_paper_trade_reaches_its_target(api):
    await add_products(api.pool, BTC)
    bus = api.app.state.core.bus
    bot = Bot(api.pool, bus)
    t = await taken(api)
    # the price reaches the take-profit on a later 1m candle
    ts = t["opened_at"].replace(second=0, microsecond=0) + timedelta(minutes=2)
    await api.pool.execute(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ('BTCUSD','1m',$1,50100,50700,50050,50650,1,'t'),"
        " ('BTCUSD','1m',$1 + interval '1 minute',50650,50660,50640,50650,1,'t')",
        ts,
    )  # the second candle is still forming: only closed candles count
    (c,) = await bot.manage()
    assert c["result"] == "tp" and c["pnl"] > 0
    assert [k for _, k, _ in await bus.read(ALERTS)].count("bot.close") == 1


async def test_a_live_trade_whose_order_was_refused_is_closed(api):
    await add_products(api.pool, BTC)
    bot = Bot(api.pool, api.app.state.core.bus)
    await taken(api, mode="live", intent=True)
    assert await bot.manage() == []
    await api.pool.execute(
        "UPDATE order_intents SET status = 'rejected', reject_reason = 'daily_loss'"
    )
    (c,) = await bot.manage()
    assert c["result"] == "refused"


async def test_bot_command(api):
    await api.create_user()
    r = await api.c.post(f"{URL}/command", **slash(""))
    att = r.json()["attachments"][0]
    assert "**Risk per paper trade:** $5" in att["text"] and "**Bots on:**" in att["text"]
    for old in ("live", "paper", "off", "trades 5"):  # the pullback bot's switches are gone
        r = await api.c.post(f"{URL}/command", **slash(old))
        assert "was removed" in r.json()["text"]
    assert await api.pool.fetchval("SELECT mode FROM bot_config") == "off"
    await api.c.post(f"{URL}/command", **slash("risk 3"))  # lowering: at once
    assert float(await api.pool.fetchval("SELECT risk_usd FROM bot_config")) == 3
    for bad in ("risk x", "risk -1", "risk nan"):
        r = await api.c.post(f"{URL}/command", **slash(bad))
        assert "Use" in r.json()["text"]
    r = await api.c.post(f"{URL}/command", **slash("risk 10"))  # raising: code
    assert "authenticator code" in r.json()["attachments"][0]["text"]
    assert float(await api.pool.fetchval("SELECT risk_usd FROM bot_config")) == 3
    r = await api.c.post(f"{URL}/command", **slash("confirm 000000"))
    assert "Not changed" in r.json()["text"]
    r = await api.c.post(f"{URL}/command", **slash(f"confirm {await api.code()}"))
    assert "risk usd 10" in r.json()["text"]
    assert float(await api.pool.fetchval("SELECT risk_usd FROM bot_config")) == 10
    assert (
        await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'bot.config'") == 2
    )
    r = await api.c.post(f"{URL}/command", **slash("week"))  # the weekly report, now
    att = r.json()["attachments"][0]
    assert "Weekly report" in att["title"] and att["fields"][2]["value"] == "none closed"
    assert "Orders refused by Risk" in att["text"]


async def test_bot_api(api):
    await add_products(api.pool, BTC)
    await api.create_user()
    await api.login()
    await taken(api, "api1")
    r = await api.req("GET", "/bot")
    assert r.status_code == 200
    j = r.json()
    assert set(j["config"]) == {"risk_usd", "updated_by", "updated_at", "params"}
    assert j["open"][0]["symbol"] == "BTCUSD"
    assert j["trades"][0]["mode"] == "paper" and j["paper"]["today"] == 1


async def test_bot_config_from_the_app(api):
    await api.create_user()
    await api.login()
    j = (await api.req("GET", "/bot")).json()
    assert j["config"]["params"]["trend_tfs"] == ["1h", "4h"] and j["param_defaults"]
    await api.expire_stepup()
    put = lambda body: api.req("PUT", "/bot/config", json=body)  # noqa: E731
    # the setup cards' settings and a lower risk: at once
    p = {**j["param_defaults"], "direction": "long", "zone_atr": 0.8}
    assert (await put({"params": p, "risk_usd": "3"})).status_code == 200
    assert (await put({"params": {**p, "zone_atr": 9}})).status_code == 422  # out of range
    # a higher risk: step-up
    assert (await put({"risk_usd": "10"})).status_code == 403
    await api.step_up()
    assert (await put({"risk_usd": "10"})).status_code == 200
    # the removed bot's switch does nothing
    assert (await put({"mode": "live"})).json() == {"changed": {}}
    assert await api.pool.fetchval("SELECT mode FROM bot_config") == "off"
    cfg = (await api.req("GET", "/bot")).json()["config"]
    assert cfg["params"]["direction"] == "long" and float(cfg["risk_usd"]) == 10
    assert (
        await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'bot.config'") == 2
    )


async def candle(api, ts, high, low) -> None:
    await api.pool.execute(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ('BTCUSD','1m',$1,$2,$2,$3,$3,1,'t')",
        ts,
        high,
        low,
    )


async def test_paper_limit_entry_fills_then_take_profit(api):
    await add_products(api.pool, BTC)
    bus = api.app.state.core.bus
    bot = Bot(api.pool, bus)
    t = await taken(api, "w2", limit=True)
    assert await bot.manage() == []  # nothing reached the entry yet
    m0 = t["opened_at"].replace(second=0, microsecond=0)
    await candle(api, m0 + timedelta(minutes=1), 50_150, 50_050)  # not down to 50,000
    await candle(api, m0 + timedelta(minutes=2), 50_100, 49_950)  # fills
    assert await bot.manage() == []
    row = await api.pool.fetchrow(
        "SELECT filled_at, closed_at FROM bot_trades WHERE id=$1", t["id"]
    )
    assert row["filled_at"] == m0 + timedelta(minutes=2) and row["closed_at"] is None
    await candle(api, m0 + timedelta(minutes=3), 50_650, 50_000)  # take-profit 50,600
    await candle(api, m0 + timedelta(minutes=4), 50_600, 50_590)  # forming: not used yet
    (c,) = await bot.manage()
    assert c["result"] == "tp" and c["pnl"] > 0
    titles = [d.get("title", "") for _, k, d in await bus.read(ALERTS) if k == "bot.open"]
    assert any("LIMIT FILLED" in x for x in titles)


async def test_paper_limit_expires_and_is_not_a_trade(api):
    await add_products(api.pool, BTC)
    bot = Bot(api.pool, api.app.state.core.bus)
    t = await taken(api, "x1", limit=True)
    await api.pool.execute(
        "UPDATE bot_trades SET expires_at = now() - interval '1 min' WHERE id = $1", t["id"]
    )
    (c,) = await bot.manage()
    assert c["result"] == "cancelled" and c["pnl"] is None
    st = await bot.status()
    assert st["paper"]["today"] == 0 and st["paper"]["closed"] == 0


async def test_paper_limit_fill_candle_that_also_hits_the_stop(api):
    await add_products(api.pool, BTC)
    bot = Bot(api.pool, api.app.state.core.bus)
    t = await taken(api, "y1", limit=True)
    m0 = t["opened_at"].replace(second=0, microsecond=0)
    await candle(api, m0 + timedelta(minutes=1), 50_100, 49_600)  # entry and stop 49,700
    (c,) = await bot.manage()
    assert c["result"] == "sl" and c["pnl"] < 0
    # graded in R like every trade (the circuit breaker and the coach count R)
    r = await api.pool.fetchrow("SELECT r_mult, pnl_usd, risk_usd FROM bot_trades")
    assert r["r_mult"] is not None and r["r_mult"] < -0.9
    assert abs(float(r["r_mult"]) - float(r["pnl_usd"] / r["risk_usd"])) < 0.001


async def test_live_limit_entry_cancelled_at_expiry_or_filled(api):
    await add_products(api.pool, BTC)
    bot = Bot(api.pool, api.app.state.core.bus)
    t = await taken(api, "L1", mode="live", limit=True, intent=True)
    it = await api.pool.fetchrow("SELECT id, params, client_order_id FROM order_intents")
    p = jsonx.loads(it["params"])
    assert p["kind"] == "limit" and float(p["limit_price"]) == 50_000
    assert p["bracket_stop_loss_price"] and p["bracket_take_profit_price"]
    await api.pool.execute("UPDATE order_intents SET status = 'done'")

    async def order(state: str, unfilled: int, avg=None) -> None:
        await api.pool.execute(
            "INSERT INTO orders (id, client_order_id, intent_id, origin, symbol, side, order_type,"
            " size, unfilled_size, limit_price, average_fill_price, state, raw)"
            " VALUES (1, $1, $2, 'bot', 'BTCUSD', 'buy', 'limit_order', 16, $3, 50000, $4, $5,"
            " '{}') ON CONFLICT (id) DO UPDATE SET state = $5, unfilled_size = $3,"
            " average_fill_price = $4",
            it["client_order_id"],
            it["id"],
            unfilled,
            avg,
            state,
        )

    await order("open", 16)
    assert await bot.manage() == []  # resting
    await api.pool.execute("UPDATE bot_trades SET expires_at = now() - interval '1 min'")
    assert await bot.manage() == []
    cancel = await api.pool.fetchrow(
        "SELECT origin, params FROM order_intents WHERE action = 'cancel'"
    )
    assert cancel["origin"] == "bot"
    assert jsonx.loads(cancel["params"])["client_order_id"] == it["client_order_id"]
    await order("cancelled", 16)
    (c,) = await bot.manage()
    assert c["result"] == "cancelled"

    # a second one fills
    t = await taken(api, "L2", mode="live", limit=True, intent=True)
    it = await api.pool.fetchrow(
        "SELECT id, client_order_id FROM order_intents WHERE id = $1", t["intent_id"]
    )
    await api.pool.execute("UPDATE order_intents SET status = 'done' WHERE id = $1", it["id"])
    await api.pool.execute("DELETE FROM orders")
    await order("closed", 0, 49_998)
    assert await bot.manage() == []
    row = await api.pool.fetchrow("SELECT filled_at, entry FROM bot_trades WHERE id = $1", t["id"])
    assert row["filled_at"] is not None and float(row["entry"]) == 49_998


async def test_live_limit_cancelled_when_another_position_appears(api):
    await add_products(api.pool, BTC)
    bot = Bot(api.pool, api.app.state.core.bus)
    await taken(api, "P1", mode="live", limit=True, intent=True)
    it = await api.pool.fetchrow("SELECT id, client_order_id FROM order_intents")
    await api.pool.execute("UPDATE order_intents SET status = 'done'")
    await api.pool.execute(
        "INSERT INTO orders (id, client_order_id, intent_id, origin, symbol, side, order_type,"
        " size, unfilled_size, state, raw) VALUES (2, $1, $2, 'bot', 'BTCUSD', 'buy',"
        " 'limit_order', 16, 16, 'open', '{}')",
        it["client_order_id"],
        it["id"],
    )
    await api.pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, raw) VALUES ('BTCUSD', 5, 50100, '{}')"
    )
    assert await bot.manage() == []
    assert await api.pool.fetchval("SELECT count(*) FROM order_intents WHERE action = 'cancel'")


async def test_usd_inr_rate_shown_in_bot_messages(api):
    await api.create_user()
    await api.login()
    assert (await api.req("GET", "/app-config")).json()["usd_inr"] is None
    r = await api.req("PUT", "/display/usd-inr", json={"usd_inr": "85.5"})
    assert r.status_code == 200
    assert float((await api.req("GET", "/app-config")).json()["usd_inr"]) == 85.5
    assert (await api.req("PUT", "/display/usd-inr", json={"usd_inr": "0"})).status_code == 422
    assert await api.pool.fetchval(
        "SELECT count(*) FROM audit_log WHERE action = 'display.usd_inr'"
    )
    await add_products(api.pool, BTC)
    bus = api.app.state.core.bus
    bot = Bot(api.pool, bus)
    t = await taken(api, "inr1")
    ts = t["opened_at"].replace(second=0, microsecond=0) + timedelta(minutes=2)
    await api.pool.execute(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ('BTCUSD','1m',$1,50100,50700,50050,50650,1,'t'),"
        " ('BTCUSD','1m',$1 + interval '1 minute',50650,50660,50640,50650,1,'t')",
        ts,
    )
    assert len(await bot.manage()) == 1
    close = next(d for _, k, d in await bus.read(ALERTS) if k == "bot.close")
    assert "(≈ +₹" in close["title"]
    # the strategy is named and the card is a table
    assert "· Pullback setups (7m EMA)" in close["title"]
    from engine.common.mmformat import alert_message

    t = alert_message("important", "bot.close", close["title"], "", close)["attachments"][0]
    assert ":robot_face: **Strategy:** Pullback setups (7m EMA) · **PAPER**" in t["text"]
    assert "| :checkered_flag: **Exit** |" in t["text"] and "**Result:** take-profit" in t["text"]
    assert "fields" not in t  # not the raw key / value list
    # cleared: no rupees anywhere
    r = await api.req("PUT", "/display/usd-inr", json={"usd_inr": None})
    assert r.status_code == 200 and (await api.req("GET", "/app-config")).json()["usd_inr"] is None


async def test_paper_strategy_trade_trails_and_closes(api):
    from decimal import Decimal as D

    from engine.agents.setups.bot import open_paper_trade

    await add_products(api.pool, BTC)
    bus = api.app.state.core.bus
    trail = {"stop0": 49700, "atr": 100, "mult": 2, "after_r": 1, "be_r": 0}  # R = 300
    t = await open_paper_trade(api.pool, bus, "ob_zones_7m", "BTCUSD", "buy", 1000, D(50000),
                               D(49700), D(80000), "ref1", trail)  # fmt: skip
    bot = Bot(api.pool, bus)
    start = t["opened_at"].replace(second=0, microsecond=0)

    async def bar(i, high, low):
        await api.pool.execute(
            "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
            " VALUES ('BTCUSD','1m',$1,$2,$2,$3,$3,1,'t')",
            start + timedelta(minutes=i),
            high,
            low,
        )

    await bar(1, 50500, 50100)  # +500 = 1.67R: stop trails to 50500 - 200
    assert await bot.manage() == []
    assert await api.pool.fetchval("SELECT stop_loss FROM bot_trades") == 50300
    await bar(2, 50400, 50250)  # back through the trailed stop
    (_closed,) = await bot.manage()
    row = await api.pool.fetchrow("SELECT result, exit_price, pnl_usd FROM bot_trades")
    assert row["result"] == "trail" and row["exit_price"] == 50300 and row["pnl_usd"] > 0


async def test_paper_bot_trade_trails_by_the_global_rule(api):
    """Global trailing switch on (default): a paper bot trade trails exactly as TrailManager
    trails a live one: 10 x ATR(30m) behind the best price once 1R in profit."""
    await add_products(api.pool, BTC)
    bot = Bot(api.pool, api.app.state.core.bus)
    t = await taken(api, "trail1", tp=60_000)  # far away: the trail does the exit
    m0 = t["opened_at"].replace(second=0, microsecond=0)
    hist = [(m0 - timedelta(minutes=600 - i), 50_000) for i in range(600)]  # ATR(30m) ~ 100
    run = [(m0 + timedelta(minutes=i), 51_000) for i in (1, 2)]  # +1000 = 3.3R
    await api.pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ('BTCUSD','1m',$1,$2::numeric,$2::numeric + 50,$2::numeric - 50,$2::numeric,"
        " 1,'t') ON CONFLICT DO NOTHING",
        hist + run,
    )
    assert await bot.manage() == []
    stop = await api.pool.fetchval("SELECT stop_loss FROM bot_trades WHERE id = $1", t["id"])
    assert 50_000 < stop < 51_050  # best 51,050 minus 10 x ATR, above the entry
    await api.pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ('BTCUSD','1m',$1,$2::numeric,$2::numeric + 50,$2::numeric - 50,$2::numeric,"
        " 1,'t')",
        [(m0 + timedelta(minutes=3), 49_900), (m0 + timedelta(minutes=4), 49_900)],
    )
    (c,) = await bot.manage()
    row = await api.pool.fetchrow("SELECT result, exit_price FROM bot_trades WHERE id=$1", t["id"])
    assert row["result"] == "trail" and row["exit_price"] == stop and c["result"] == "trail"


async def test_bot_report_command(api):
    await api.pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd)"
        " VALUES ('paper','ob_zones_7m','BTCUSD','buy',10,50000,49700,50600,5,'rp1',"
        " now() - interval '1 hour', now() - interval '1 hour', 'tp', 10)"
    )
    r = (await api.c.post(f"{URL}/command", **slash("report"))).json()
    assert r["response_type"] == "in_channel"
    att = r["attachments"][0]
    assert "Daily auto-trading report" in att["title"] and "ob_zones_7m" in att["text"]
    r = (await api.c.post(f"{URL}/command", **slash("report month"))).json()
    assert "so far" in r["attachments"][0]["title"]
    r = (await api.c.post(f"{URL}/command", **slash("report year"))).json()
    assert r["response_type"] == "ephemeral" and "/bot report week" in r["text"]


async def test_leaderboard_ranks_closed_and_open_trades(api):
    await add_products(api.pool, BTC)
    await api.create_user()
    await api.login()
    for i, (strat, pnl) in enumerate([("ob_zones_7m", 10), ("ob_zones_7m", -5), ("ob_bands", 4)]):
        await api.pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, filled_at, closed_at, result, pnl_usd)"
            " VALUES ('paper',$1,'BTCUSD','buy',10,50000,49700,50600,5,$2,now(),now(),now(),"
            " 'tp',$3)",
            strat, f"lb{i}", pnl,
        )  # fmt: skip
    # ob_bands also has an open trade: 1000 contracts x 0.001 x +300 = +$300 = +1R on $300 risk
    await api.pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, opened_at, filled_at)"
        " VALUES ('paper','ob_bands','BTCUSD','buy',1000,50000,49700,60000,300,'lbo',now(),now())"
    )
    await api.pool.execute(
        "INSERT INTO mark_prices (symbol, ts, price) VALUES ('BTCUSD', now(), 50300)"
    )
    r = await api.req("GET", "/bot/leaderboard?mode=paper&period=today")
    assert r.status_code == 200
    rows = r.json()["rows"]
    assert [(x["rank"], x["strategy"]) for x in rows] == [(1, "ob_bands"), (2, "ob_zones_7m")]
    m = rows[0]
    assert m["total_r"] == 0.8 and m["open"] == 1 and m["open_r"] == 1.0 and m["live_r"] == 1.8
    # dollars at the fixed size: 10 lots of BTC are shown as 1,000 ($4 -> $400), R unchanged
    assert m["live_usd"] == 700.0 and rows[1]["live_r"] == 1.0 and rows[1]["live_usd"] == 500.0
    (x,) = m["symbols"]
    assert (x["symbol"], x["trades"], x["r"], x["usd"]) == ("BTCUSD", 1, 1.8, 700.0)
    assert x["open"] == {"side": "buy", "size": 1000, "entry": 50000.0}
    assert rows[1]["symbols"][0]["open"] is None
    assert (await api.req("GET", "/bot/leaderboard?mode=live&period=all")).json()["rows"] == []
    assert (await api.req("GET", "/bot/leaderboard?period=year")).status_code == 422


async def test_ob_signal_alerts_once_per_fresh_signal(api, monkeypatch):
    import engine.agents.setups as setups_mod
    from engine.agents.setups import SetupsAgent

    now = 1_797_000_000.0
    sig = {"time": int(now) - 900, "close_time": int(now) - 480, "side": "buy", "entry": 45000.0,
           "stop": 44600.0, "risk_points": 400.0, "target_2r": 45800.0, "target_4r": 46600.0,
           "trend": "up"}  # fmt: skip
    old = {**sig, "time": int(now) - 9000, "close_time": int(now) - 8580}

    near = {**sig, "time": int(now) - 600, "status": "filtered",
            "why": "entry outside the 3-day value area",
            "zone": {"top": 45100.0, "btm": 44900.0, "since": int(now) - 86400}}  # fmt: skip

    down = {"stop": 45400.0, "target_2r": 44200.0, "target_4r": 43400.0}  # a SELL's levels
    rev = {**sig, **down, "time": int(now) - 2400, "close_time": int(now) - 600,
           "status": "reversal", "side": "sell", "why": "30m uptrend broken"}  # fmt: skip

    rt = {**sig, "time": int(now) - 1200, "close_time": int(now) - 780, "status": "retest",
          "after": "near miss", "why": "retest held"}  # fmt: skip

    brk = {**sig, "time": int(now) - 1100, "close_time": int(now) - 680, "status": "break",
           "side": "buy", "zone_kind": "supply", "why": "closed above",
           "guide": {"table": "zones", "trend": "down", "zone": "supply", "move": "break",
                     "means": "m", "do": "d"}}  # fmt: skip
    fl = {**sig, **down, "time": int(now) - 1000, "close_time": int(now) - 580, "status": "failed",
          "side": "sell", "why": "false break"}  # fmt: skip

    cf = {**sig, "time": int(now) - 800, "close_time": int(now) - 500, "status": "confluence",
          "score": 7, "max": 8, "why": "7/8 agree",
          "checklist": [{"name": "x", "ok": True}]}  # fmt: skip

    async def fake(pool, symbol, minutes, days, now=None):
        return {"trend": "up", "value_area": None,
                "signals": [old, sig, near, rev, rt, brk, fl, cf]}  # fmt: skip

    from engine.analysis.trend import Frame, Report
    from engine.common.mmformat import GREEN, alert_message

    def frame(tf):  # every timeframe up, RSI calm
        return Frame(tf, 45000.0, 44900.0, 44800.0, 55.0, 0.5, 1.0, 1)

    async def report(pool, symbol):
        return Report(symbol, 45000.0, [frame(t) for t in ("15m", "1h", "4h", "1d")], 9, 9,
                      "strong up", None, None, None, "")  # fmt: skip

    monkeypatch.setattr(setups_mod, "ob_signals", fake)
    monkeypatch.setattr(setups_mod, "load_report", report)
    bus = api.app.state.core.bus
    agent = SetupsAgent(api.pool, bus, ["BTCUSD"], "http://x", ob_symbols=["BTCUSD"], ob_minutes=7)
    # one alert per side: the confluence BUY speaks for the idea, near miss and retest on the
    # same candle; the reversal SELL for the failed reversal; the zone break is news of its own
    assert await agent.ob_signal_alerts(now) == 3
    [cc] = [d for _, k, d in await bus.read(ALERTS) if k == "signal.confluence"]
    assert cc["severity"] == "important" and cc["checklist"] == [{"name": "x", "ok": True}]
    assert cc["also"] == [
        "OB zone rejection at 45,000.0", "near miss at 45,000.0", "retest held at 45,000.0"
    ]  # fmt: skip
    # the clear call first: every timeframe agrees with the BUY
    assert cc["verdict"]["call"] == "BUY" and cc["verdict"]["agree"] == 4
    # 7/8 with an OB idea on the same side within 2 h: STRONG
    assert cc["strong"] and cc["title"] == (
        "🟢 BUY 4/4 · STRONG PROBABLE BUY BTCUSD (30m confluence 7/8): 45,000.0"
    )
    card = alert_message("important", "signal.confluence", cc["title"], "", cc)
    att = card["props"]["attachments"][0] if "props" in card else card["attachments"][0]
    assert att["color"] == GREEN
    assert att["text"].startswith(":point_right: **What to do:** **BUY now**")
    assert "**Timeframes:** 4 of 4 agree with the buy" in att["text"]
    assert "**Also seen:** OB zone rejection at 45,000.0" in att["text"]
    assert "Track record: 0 graded so far" in att["text"]
    # the call is kept to be graded (market_calls); the SELL reversal runs into an up 4h: WAIT
    calls = {r["source"]: r for r in await api.pool.fetch("SELECT * FROM market_calls")}
    assert calls["signal.confluence"]["call"] == "BUY"
    assert calls["signal.confluence"]["target"] == 45800.0
    assert calls["signal.reversal"]["call"] == "WAIT"
    assert "the 4h and 1d trend are against it" in calls["signal.reversal"]["why"]
    assert "signal.zone" not in calls  # a broken zone is news, not an entry: no call
    # only the confluence trade with room is paper-traded: the other ideas are alerts
    [t] = await api.pool.fetch("SELECT * FROM bot_trades")
    assert (t["strategy"], t["mode"], t["side"]) == ("confluence_wide", "paper", "buy")
    assert t["entry"] == 45000 and t["stop_loss"] < 44600 and not t["runner_managed"]
    assert await agent.ob_signal_alerts(now + 10) == 0  # same 7m candle: not checked again
    [zb] = [d for _, k, d in await bus.read(ALERTS) if k == "signal.zone"]
    assert zb["severity"] == "info" and zb["guide"]["move"] == "break" and zb["verdict"] is None
    assert zb["title"] == "Zone broken BTCUSD: supply closed through at 45,000.0, now demand"
    [rv] = [d for _, k, d in await bus.read(ALERTS) if k == "signal.reversal"]
    assert rv["title"] == "⏸️ WAIT 0/4 · Trend reversal DOWN? BTCUSD (30m): SELL idea at 45,000.0"
    assert rv["severity"] == "info" and "possible trend reversal" in rv["note"]
    assert rv["also"] == ["failed reversal at 45,000.0"]
    # the merged ones are marked in the alert log: never sent later either
    merged = await api.pool.fetch(
        "SELECT kind FROM alert_log WHERE channels->>'mattermost' = 'merged' ORDER BY kind"
    )
    assert [r["kind"] for r in merged] == [
        "signal.failed", "signal.near", "signal.ob", "signal.retest"
    ]  # fmt: skip
    for k, d in (("signal.zone", zb), ("signal.reversal", rv), ("signal.confluence", cc)):
        await api.pool.execute(
            "INSERT INTO alert_log (severity, kind, title, body, channels, payload) VALUES"
            " ('info', $2, 't', '', '{}'::jsonb, $1::jsonb)",
            jsonx.dumps(
                {"id": d["id"], "symbol": "BTCUSD", "side": d["side"], "entry": d["entry"]}
            ).decode(),
            k,
        )
    agent2 = SetupsAgent(api.pool, bus, ["BTCUSD"], "http://x", ob_symbols=["BTCUSD"], ob_minutes=7)
    assert await agent2.ob_signal_alerts(now) == 0
    # a new BUY idea half an hour later at the same price says the same again: not resent
    later = {**sig, "time": int(now) + 900, "close_time": int(now) + 1320, "entry": 45050.0}

    async def fake2(pool, symbol, minutes, days, now=None):
        return {"trend": "up", "value_area": None, "signals": [later]}

    monkeypatch.setattr(setups_mod, "ob_signals", fake2)
    agent3 = SetupsAgent(api.pool, bus, ["BTCUSD"], "http://x", ob_symbols=["BTCUSD"], ob_minutes=7)
    assert await agent3.ob_signal_alerts(now + 1800) == 0
    why = await api.pool.fetchval(
        "SELECT payload->>'merged' FROM alert_log WHERE payload->>'entry' = '45050'"
    )
    assert why == "the same call went out within the hour"


async def test_ob_signals_endpoint_without_history(api):
    await api.create_user()
    await api.login()
    r = await api.req("GET", "/market/ob-signals?symbol=BTCUSD&minutes=7")
    assert r.status_code == 200
    j = r.json()
    assert j["signals"] == [] and "backfill" in j["note"]


async def test_paper_sizes_by_risk_capped_at_one_percent_of_equity(api):
    """Paper trades risk the bot's risk per trade (not a fixed size, which made the risk swing
    with the stop), never above 1 % of the latest equity; idea trades the same."""
    from decimal import Decimal

    from engine.agents.setups import SetupsAgent
    from engine.agents.setups.bot import capped_risk

    await add_products(api.pool, BTC)
    pool = api.pool
    await pool.execute("UPDATE bot_config SET risk_usd = 200")
    assert await capped_risk(pool, Decimal(200)) == 200  # no equity known: as set
    await pool.execute(
        "INSERT INTO wallet_snapshots (ts, asset, balance, equity, raw) VALUES (now(), 'USD',"
        " 13500, 13500, '{}')"
    )
    assert await capped_risk(pool, Decimal(200)) == Decimal("135.00")
    assert await capped_risk(pool, Decimal(50)) == 50
    bus = api.app.state.core.bus
    bot = Bot(pool, bus, 1000)
    agent = SetupsAgent(pool, bus, ["BTCUSD"], "http://x", bot=bot)
    # stop 300 points away: $135 / (300 x 0.001) = 450 contracts (a fixed 1000 risked $300)
    s = {"side": "sell", "entry": 46000.0, "stop": 46300.0, "target_2r": 45400.0, "time": 1}
    await agent._paper_idea("confluence_wide", "BTCUSD", s)
    t = await pool.fetchrow("SELECT size, risk_usd FROM bot_trades")
    assert t["size"] == 450 and t["risk_usd"] == Decimal("135.00")


def test_idea_paper_trade_goes_to_break_even_at_08r():
    from decimal import Decimal as Dd

    from engine.agents.setups.bot import paper_exit_be

    e, sl, tp, be, r = Dd(100), Dd(90), Dd(120), Dd("0.8"), Dd(10)
    # reaches 108 (+0.8R), then falls back to entry: closed at entry (stop moved)
    assert paper_exit_be("buy", e, sl, tp, be, r, [(Dd(108), Dd(99)), (Dd(104), Dd(99))]) == (
        "trail", e, e)  # fmt: skip
    # never +0.8R: the first stop
    assert paper_exit_be("buy", e, sl, tp, be, r, [(Dd(105), Dd(89))])[:2] == ("sl", sl)
    # the target
    assert paper_exit_be("buy", e, sl, tp, be, r, [(Dd(121), Dd(99))])[:2] == ("tp", tp)
    # open, stop moved: reported so the row shows it
    assert paper_exit_be("sell", e, Dd(110), Dd(80), be, r, [(Dd(101), Dd(92))]) == (
        None, None, e)  # fmt: skip

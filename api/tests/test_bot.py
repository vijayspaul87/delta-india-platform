"""Auto-trading bot: paper trade from setup to take-profit; caps; live -> bot intent to Risk;
/bot status, off / paper at once, live and raising caps only with the authenticator code."""

from datetime import UTC, datetime, timedelta

import pytest

from api.tests.test_phase5_api import BTC, add_products
from engine.agents.setups.bot import Bot
from engine.analysis.entry import Setup
from engine.common import jsonx
from engine.common.trading.streams import ALERTS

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


def setup(sid: str = "s1", entry: float = 50_000) -> Setup:
    return Setup(
        "BTCUSD",
        "ready",
        "buy",
        entry,
        entry - 300,
        entry + 600,
        2,
        1.8,
        created=int.from_bytes(sid.encode()) % 10**6 * 300,  # each sid its own setup id
        valid_until=0,
        price=entry,
    )


def slash(text: str) -> dict:
    return {
        "content": f"token=tok&command=/bot&user_name=vijay&text={text}",
        "headers": {"content-type": "application/x-www-form-urlencoded"},
    }


async def test_paper_trade_and_caps(api):
    await add_products(api.pool, BTC)
    bus = api.app.state.core.bus
    bot = Bot(api.pool, bus)
    t = await bot.consider(setup())
    assert t and t["mode"] == "paper" and t["size"] == 16 and float(t["risk_usd"]) == 4.8
    assert await bot.consider(setup("s2")) is None  # one open trade per symbol
    assert await bot.consider(setup("s1")) is None  # each setup once
    wait = setup("s3")
    wait.status = "wait"
    assert await bot.consider(wait) is None  # READY only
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
    kinds = [k for _, k, _ in await bus.read(ALERTS)]
    assert kinds.count("bot.open") == 1 and kinds.count("bot.close") == 1
    # paper has no daily cap (3 a day is for live): it keeps taking trades
    for sid in ("a", "b", "c"):
        x = await bot.consider(setup(sid))
        assert x, bot.last_skip
        await api.pool.execute(
            "UPDATE bot_trades SET closed_at = now(), result = 'sl', pnl_usd = -1 WHERE id = $1",
            x["id"],
        )
    # ... until three longs lost in a row: longs cool down (any strategy, paper too)
    assert await bot.consider(setup("d")) is None
    assert bot.last_skip.startswith("side cooldown: 3 losing BTCUSD longs")


async def test_live_mode_sends_bot_intent(api):
    await add_products(api.pool, BTC)
    await api.pool.execute("UPDATE bot_config SET mode = 'live'")
    bot = Bot(api.pool, api.app.state.core.bus)
    t = await bot.consider(setup("L1"))
    assert t and t["mode"] == "live" and t["intent_id"]
    row = await api.pool.fetchrow("SELECT origin, action, params FROM order_intents")
    p = jsonx.loads(row["params"])
    assert row["origin"] == "bot" and p["kind"] == "market" and p["size"] == 16
    assert p["bracket_stop_loss_price"] and p["bracket_take_profit_price"]
    await api.pool.execute(
        "UPDATE order_intents SET status = 'rejected', reject_reason = 'daily_loss'"
    )
    (c,) = await bot.manage()
    assert c["result"] == "refused"
    # kill switch on: no new trades
    await api.pool.execute("UPDATE kill_switch SET active = true")
    assert await bot.consider(setup("L2")) is None


async def test_bot_command(api):
    await api.create_user()
    r = await api.c.post(f"{URL}/command", **slash(""))
    att = r.json()["attachments"][0]
    assert "PAPER" in att["text"] and "$5 risk per trade" in att["text"]
    r = await api.c.post(f"{URL}/command", **slash("live"))
    assert "authenticator code" in r.json()["attachments"][0]["text"]
    assert await api.pool.fetchval("SELECT mode FROM bot_config") == "paper"
    r = await api.c.post(f"{URL}/command", **slash("confirm 000000"))
    assert "Not changed" in r.json()["text"]
    r = await api.c.post(f"{URL}/command", **slash(f"confirm {await api.code()}"))
    assert "mode live" in r.json()["text"]
    assert await api.pool.fetchval("SELECT mode FROM bot_config") == "live"
    r = await api.c.post(f"{URL}/command", **slash("paper"))  # back to paper: at once
    assert await api.pool.fetchval("SELECT mode FROM bot_config") == "paper"
    await api.c.post(f"{URL}/command", **slash("risk 3"))  # lowering: at once
    assert float(await api.pool.fetchval("SELECT risk_usd FROM bot_config")) == 3
    r = await api.c.post(f"{URL}/command", **slash("risk 10"))  # raising: code
    assert "authenticator code" in r.json()["attachments"][0]["text"]
    assert float(await api.pool.fetchval("SELECT risk_usd FROM bot_config")) == 3
    assert (
        await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'bot.config'") == 3
    )
    r = await api.c.post(f"{URL}/command", **slash("week"))  # the weekly report, now
    att = r.json()["attachments"][0]
    assert "Weekly report" in att["title"] and att["fields"][2]["value"] == "none closed"
    assert "Orders refused by Risk" in att["text"]
    _ = datetime.now(UTC)


async def test_bot_api(api):
    await add_products(api.pool, BTC)
    await api.create_user()
    await api.login()
    await Bot(api.pool, api.app.state.core.bus).consider(setup("api1"))
    r = await api.req("GET", "/bot")
    assert r.status_code == 200
    j = r.json()
    assert j["config"]["mode"] == "paper" and j["open"][0]["symbol"] == "BTCUSD"
    assert j["trades"][0]["mode"] == "paper" and j["paper"]["today"] == 1


async def test_bot_config_from_the_app(api):
    await api.create_user()
    await api.login()
    j = (await api.req("GET", "/bot")).json()
    assert j["config"]["params"]["trend_tfs"] == ["1h", "4h"] and j["param_defaults"]
    await api.expire_stepup()
    put = lambda body: api.req("PUT", "/bot/config", json=body)  # noqa: E731
    # paper strategy changes and lowering caps: at once
    p = {**j["param_defaults"], "direction": "long", "zone_atr": 0.8}
    assert (await put({"params": p, "risk_usd": "3"})).status_code == 200
    assert (await put({"mode": "off"})).status_code == 200
    assert (await put({"params": {**p, "zone_atr": 9}})).status_code == 422  # out of range
    # going live and raising a cap: step-up
    assert (await put({"mode": "live"})).status_code == 403
    assert (await put({"risk_usd": "10"})).status_code == 403
    await api.step_up()
    assert (await put({"mode": "live", "risk_usd": "10"})).status_code == 200
    await api.expire_stepup()
    # changing the strategy of a live bot: step-up
    assert (await put({"params": {**p, "touch_bars": 3}})).status_code == 403
    assert (await put({"mode": "paper"})).status_code == 200  # back to paper: at once
    cfg = (await api.req("GET", "/bot")).json()["config"]
    assert cfg["mode"] == "paper" and cfg["params"]["direction"] == "long"
    assert float(cfg["risk_usd"]) == 10
    assert (
        await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'bot.config'") == 4
    )


def wait_setup(sid: str, entry: float = 50_000, price: float = 50_200) -> Setup:
    """A WAIT setup: price still above the entry (a long waiting for the pullback)."""
    s = setup(sid, entry)
    s.status, s.price = "wait", price
    return s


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
    assert await bot.consider(wait_setup("w0")) is None  # limit entries off: READY only
    await api.pool.execute("UPDATE bot_config SET limit_entries = true, limit_wait_min = 15")
    in_zone = wait_setup("w1", price=49_990)  # price already at / past the entry: not a limit
    assert await bot.consider(in_zone) is None
    t = await bot.consider(wait_setup("w2"))
    assert t and t["entry_kind"] == "limit" and t["filled_at"] is None and t["expires_at"]
    assert await bot.consider(setup("r1")) is None  # the waiting limit is the symbol's trade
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
    assert any("LIMIT LONG" in x and "waits 15 min" in x for x in titles)
    assert any("LIMIT FILLED" in x for x in titles)


async def test_paper_limit_expires_and_is_not_a_trade(api):
    await add_products(api.pool, BTC)
    await api.pool.execute("UPDATE bot_config SET limit_entries = true")
    bot = Bot(api.pool, api.app.state.core.bus)
    t = await bot.consider(wait_setup("x1"))
    await api.pool.execute(
        "UPDATE bot_trades SET expires_at = now() - interval '1 min' WHERE id = $1", t["id"]
    )
    (c,) = await bot.manage()
    assert c["result"] == "cancelled" and c["pnl"] is None
    st = await bot.status()
    assert st["paper"]["today"] == 0 and st["paper"]["closed"] == 0
    assert await bot.consider(wait_setup("x2"))  # the symbol is free again


async def test_paper_limit_fill_candle_that_also_hits_the_stop(api):
    await add_products(api.pool, BTC)
    await api.pool.execute("UPDATE bot_config SET limit_entries = true")
    bot = Bot(api.pool, api.app.state.core.bus)
    t = await bot.consider(wait_setup("y1"))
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
    await api.pool.execute("UPDATE bot_config SET mode = 'live', limit_entries = true")
    bot = Bot(api.pool, api.app.state.core.bus)
    t = await bot.consider(wait_setup("L1"))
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
    t = await bot.consider(wait_setup("L2"))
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
    await api.pool.execute("UPDATE bot_config SET mode = 'live', limit_entries = true")
    bot = Bot(api.pool, api.app.state.core.bus)
    await bot.consider(wait_setup("P1"))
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


async def test_limit_entries_setting_from_the_app(api):
    await api.create_user()
    await api.login()
    await api.expire_stepup()
    put = lambda body: api.req("PUT", "/bot/config", json=body)  # noqa: E731
    assert (await put({"limit_entries": True, "limit_wait_min": 30})).status_code == 200  # paper
    assert (await put({"limit_entries": False})).status_code == 200
    await api.step_up()
    assert (await put({"mode": "live"})).status_code == 200
    await api.expire_stepup()
    assert (await put({"limit_entries": True})).status_code == 403  # live: needs the code
    assert (await put({"limit_wait_min": 10})).status_code == 200  # shorter: at once
    assert (await put({"limit_wait_min": 200})).status_code == 422
    await api.step_up()
    assert (await put({"limit_entries": True})).status_code == 200
    cfg = (await api.req("GET", "/bot")).json()["config"]
    assert cfg["limit_entries"] is True and cfg["limit_wait_min"] == 10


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
    t = await bot.consider(setup("inr1"))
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
    assert "· Pullback setups (3m EMA)" in close["title"]
    from engine.common.mmformat import alert_message

    t = alert_message("important", "bot.close", close["title"], "", close)["attachments"][0]
    assert ":robot_face: **Strategy:** Pullback setups (3m EMA) · **PAPER**" in t["text"]
    assert "| :checkered_flag: **Exit** |" in t["text"] and "**Result:** take-profit" in t["text"]
    assert "fields" not in t  # not the raw key / value list
    # cleared: no rupees anywhere
    r = await api.req("PUT", "/display/usd-inr", json={"usd_inr": None})
    assert r.status_code == 200 and (await api.req("GET", "/app-config")).json()["usd_inr"] is None


async def test_bot_says_why_it_skipped_a_setup(api):
    await add_products(api.pool, BTC)
    bot = Bot(api.pool, api.app.state.core.bus)
    w = setup("why1")
    w.status, w.price = "wait", w.entry + 200  # a WAIT setup above the entry: a limit wait
    assert await bot.consider(w) is None
    assert bot.last_mode == "paper" and "limit entries are off" in bot.last_skip
    await api.pool.execute("UPDATE bot_config SET mode = 'off'")
    assert await bot.consider(setup("why2")) is None and "bot is off" in bot.last_skip
    await api.pool.execute("UPDATE bot_config SET mode = 'live', max_trades_day = 0")
    assert await bot.consider(setup("why3")) is None and "trades are used" in bot.last_skip
    await api.pool.execute("UPDATE bot_config SET mode = 'paper'")
    assert await bot.consider(setup("why4"))  # no daily cap on paper


async def test_bot_trades_only_trade_symbols(api):
    await add_products(api.pool, BTC)
    bot = Bot(api.pool, api.app.state.core.bus, ["BTCUSD"])
    eth = setup("e1")
    eth.symbol = "ETHUSD"
    assert await bot.consider(eth) is None
    assert bot.last_skip == "the bot trades only BTCUSD (TRADE_SYMBOLS)"
    assert await bot.consider(setup("b1"))  # BTC still trades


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
    s = setup("trail1")
    s.take_profit = 60_000  # far away: the trail does the exit
    t = await bot.consider(s)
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
    for i, (strat, pnl) in enumerate([("ob_zones_7m", 10), ("ob_zones_7m", -5), ("mtf_trend", 4)]):
        await api.pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, filled_at, closed_at, result, pnl_usd)"
            " VALUES ('paper',$1,'BTCUSD','buy',10,50000,49700,50600,5,$2,now(),now(),now(),"
            " 'tp',$3)",
            strat, f"lb{i}", pnl,
        )  # fmt: skip
    # mtf_trend also has an open trade: 1000 contracts x 0.001 x +300 = +$300 = +1R on $300 risk
    await api.pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, opened_at, filled_at)"
        " VALUES ('paper','mtf_trend','BTCUSD','buy',1000,50000,49700,60000,300,'lbo',now(),now())"
    )
    await api.pool.execute(
        "INSERT INTO mark_prices (symbol, ts, price) VALUES ('BTCUSD', now(), 50300)"
    )
    r = await api.req("GET", "/bot/leaderboard?mode=paper&period=today")
    assert r.status_code == 200
    rows = r.json()["rows"]
    assert [(x["rank"], x["strategy"]) for x in rows] == [(1, "mtf_trend"), (2, "ob_zones_7m")]
    m = rows[0]
    assert m["total_r"] == 0.8 and m["open"] == 1 and m["open_r"] == 1.0 and m["live_r"] == 1.8
    assert m["live_usd"] == 304.0 and rows[1]["live_r"] == 1.0
    assert (await api.req("GET", "/bot/leaderboard?mode=live&period=all")).json()["rows"] == []
    assert (await api.req("GET", "/bot/leaderboard?period=year")).status_code == 422


async def test_ob_signal_alerts_once_per_fresh_signal(api, monkeypatch):
    import engine.agents.setups as setups_mod
    from engine.agents.setups import SetupsAgent

    # paused by default since migration 0074: the owner turned it back on
    await api.pool.execute("UPDATE strategies SET paused = false WHERE name = 'missed_retest'")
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

    async def deep_pullback(pool, symbol, now=None):
        return {"symbol": symbol, "ema": "up", "structure": "down", "side": "buy"}

    from engine.analysis.trend import Frame, Report
    from engine.common.mmformat import GREEN, alert_message

    def frame(tf):  # every timeframe up, RSI calm
        return Frame(tf, 45000.0, 44900.0, 44800.0, 55.0, 0.5, 1.0, 1)

    async def report(pool, symbol):
        return Report(symbol, 45000.0, [frame(t) for t in ("15m", "1h", "4h", "1d")], 9, 9,
                      "strong up", None, None, None, "")  # fmt: skip

    monkeypatch.setattr(setups_mod, "ob_signals", fake)
    monkeypatch.setattr(setups_mod, "club_now", deep_pullback)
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
    assert att["text"].startswith("### 🟢 **BUY** 🟢 · 4 of 4 timeframes agree")
    assert "**Also seen:** OB zone rejection at 45,000.0" in att["text"]
    assert "Track record: 0 graded so far" in att["text"]
    # the call is kept to be graded (market_calls); the SELL reversal runs into an up 4h: WAIT
    calls = {r["source"]: r for r in await api.pool.fetch("SELECT * FROM market_calls")}
    assert calls["signal.confluence"]["call"] == "BUY"
    assert calls["signal.confluence"]["target"] == 45800.0
    assert calls["signal.reversal"]["call"] == "WAIT"
    assert "the 4h and 1d trend are against it" in calls["signal.reversal"]["why"]
    assert "signal.zone" not in calls  # a broken zone is news, not an entry: no call
    # and the "confluence" strategy took it in paper: entry, the idea's stop, 2R target
    t = await api.pool.fetchrow("SELECT * FROM bot_trades WHERE strategy = 'confluence'")
    assert t["mode"] == "paper" and t["side"] == "buy" and t["entry"] == 45000
    assert t["stop_loss"] == 44600 and t["take_profit"] == 45800 and not t["runner_managed"]
    # every idea type is still paper-traded as its own strategy, merged into an alert or not
    # (the zone break has no entry; a near miss is a setup a filter rejected: not traded)
    strategies = {
        r["strategy"]
        for r in await api.pool.fetch("SELECT strategy FROM bot_trades WHERE mode = 'paper'")
    }
    # the confluence BUY came with the 4h trend after the 4h structure broke down: the clubbed
    # strategy took it too (and the alert says so)
    assert strategies == {
        "confluence", "confluence_strong", "club_pullback", "confluence_wide",
        "missed_reversal", "missed_retest",
        "missed_failed",
    }  # fmt: skip
    assert cc["club"] and "Club setup: a deep pullback" in cc["note"]
    tr = jsonx.loads(t["trail"]) if isinstance(t["trail"], str) else t["trail"]
    assert tr == {"be_r": 0.8, "risk_pts": 400.0}  # break-even at +0.8R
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
    bot = Bot(pool, bus, ["BTCUSD"], 1000)
    agent = SetupsAgent(pool, bus, ["BTCUSD"], "http://x", bot=bot)
    await pool.execute("UPDATE strategies SET state = 'paper', paused = false"
                       " WHERE name = 'confluence'")  # fmt: skip
    # stop 300 points away: $135 / (300 x 0.001) = 450 contracts (a fixed 1000 risked $300)
    s = {"side": "sell", "entry": 46000.0, "stop": 46300.0, "target_2r": 45400.0, "time": 1}
    await agent._paper_idea("confluence", "BTCUSD", s)
    t = await pool.fetchrow("SELECT size, risk_usd FROM bot_trades WHERE strategy = 'confluence'")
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

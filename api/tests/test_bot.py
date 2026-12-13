"""Auto-trading bot: paper trade from setup to take-profit; caps; live -> bot intent to Risk;
/bot status, off / paper at once, live and raising caps only with the authenticator code."""

from datetime import UTC, datetime, timedelta

import orjson
import pytest

from api.tests.test_phase5_api import BTC, add_products
from engine.agents.setups.bot import Bot
from engine.analysis.entry import Setup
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
        created=0,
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
    wait = setup("s3")
    wait.status = "wait"
    assert await bot.consider(wait) is None  # READY only
    # the price reaches the take-profit on a later 1m candle
    ts = t["opened_at"].replace(second=0, microsecond=0) + timedelta(minutes=2)
    await api.pool.execute(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ('BTCUSD','1m',$1,50100,50700,50050,50650,1,'t')",
        ts,
    )
    (c,) = await bot.manage()
    assert c["result"] == "tp" and c["pnl"] > 0
    kinds = [k for _, k, _ in await bus.read(ALERTS)]
    assert kinds.count("bot.open") == 1 and kinds.count("bot.close") == 1
    # 3 trades a day: two more, then no more today
    for sid in ("a", "b"):
        x = await bot.consider(setup(sid))
        assert x
        await api.pool.execute(
            "UPDATE bot_trades SET closed_at = now(), result = 'sl', pnl_usd = -1 WHERE id = $1",
            x["id"],
        )
    assert await bot.consider(setup("c")) is None


async def test_live_mode_sends_bot_intent(api):
    await add_products(api.pool, BTC)
    await api.pool.execute("UPDATE bot_config SET mode = 'live'")
    bot = Bot(api.pool, api.app.state.core.bus)
    t = await bot.consider(setup("L1"))
    assert t and t["mode"] == "live" and t["intent_id"]
    row = await api.pool.fetchrow("SELECT origin, action, params FROM order_intents")
    p = orjson.loads(row["params"])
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

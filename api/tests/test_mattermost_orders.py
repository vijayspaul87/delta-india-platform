"""Mattermost orders: /entry setup -> Place order -> authenticator code -> intent to Risk
(origin mattermost, Risk-page size, setup SL / TP); wrong code refused; Close button."""

from datetime import UTC, datetime, timedelta

import pytest

from api.tests.test_phase5_api import BTC, add_products
from engine.common import jsonx
from engine.common.trading.limits import LimitStore
from engine.common.trading.streams import ALERTS

URL = "/integrations/mattermost"


@pytest.fixture
def settings(settings):
    return settings.model_copy(
        update={
            "mattermost_command_token": "tok1,tok2",
            "mattermost_trader": "vijay",
            "mattermost_internal_url": "http://127.0.0.1:9",
        }  # dialog open fails fast
    )


async def candles(pool, tf: str, n: int, step: timedelta, rate: float) -> None:
    t0 = datetime.now(UTC).replace(second=0, microsecond=0) - n * step
    rows = []
    for i in range(n):
        p = 50_000 * (1 + rate) ** i
        rows.append(("BTCUSD", tf, t0 + i * step, p, p * 1.0004, p * 0.9996, p))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ($1,$2,$3,$4,$5,$6,$7,1,'test')",
        rows,
    )


def slash(text: str, command: str = "/entry", token: str = "tok2") -> dict:  # noqa: S107
    return {
        "content": f"token={token}&command={command}&user_name=vijay&text={text}",
        "headers": {"content-type": "application/x-www-form-urlencoded"},
    }


@pytest.fixture
async def world(api):
    await add_products(api.pool, BTC)
    await api.create_user()
    await candles(api.pool, "1m", 300, timedelta(minutes=1), 0.0003)
    await candles(api.pool, "1h", 80, timedelta(hours=1), 0.002)
    await candles(api.pool, "4h", 80, timedelta(hours=4), 0.004)
    await LimitStore(api.pool).set("default_order_size", 7, actor="test", scope="BTCUSD")
    return api


async def test_entry_to_order_and_close(world):
    api = world
    r = await api.c.post(f"{URL}/command", **slash("btc"))
    att = r.json()["attachments"][0]
    assert "BUY" in att["title"], att
    place = att["actions"][0]["integration"]["context"]
    # pressing Place order: the dialog cannot open here, so the fallback text is shown
    r = await api.c.post(
        f"{URL}/action", json={"context": place, "trigger_id": "t", "user_name": "vijay"}
    )
    text = r.json()["ephemeral_text"]
    assert text.startswith("Type `/entry confirm ")
    sid = text.split()[3]
    r = await api.c.post(f"{URL}/command", **slash(f"confirm {sid} 000000"))
    assert "Not placed: wrong" in r.json()["text"]
    assert await api.pool.fetchval("SELECT count(*) FROM order_intents") == 0
    r = await api.c.post(f"{URL}/command", **slash(f"confirm {sid} {await api.code()}"))
    assert "LONG 7 BTCUSD" in r.json()["text"], r.json()
    row = await api.pool.fetchrow("SELECT origin, action, params FROM order_intents")
    params = jsonx.loads(row["params"])
    assert row["origin"] == "mattermost" and row["action"] == "place"
    assert params["size"] == 7 and params["kind"] == "limit" and params["side"] == "buy"
    assert params["bracket_stop_loss_price"] and params["bracket_take_profit_price"]
    # the announcement carries a signed Close button
    ann = [d for _, k, d in await api.app.state.core.bus.read(ALERTS) if k == "setup.order"]
    close = ann[-1]["mm_actions"][0]["integration"]["context"]
    # with an allowlist, another team member's click or command does nothing
    api.settings.mattermost_allowed_users = "@Vijay, u123"
    r = await api.c.post(f"{URL}/action", json={"context": close, "user_name": "guest"})
    assert "Not allowed" in r.json()["ephemeral_text"]
    guest = slash("status")
    guest["content"] = guest["content"].replace("user_name=vijay", "user_name=guest")
    r = await api.c.post(f"{URL}/command", **guest)
    assert "Not allowed" in r.json()["text"]
    r = await api.c.post(f"{URL}/action", json={"context": close, "user_name": "vijay"})
    assert "Close BTCUSD" in r.json()["ephemeral_text"]
    assert (
        await api.pool.fetchval(
            "SELECT count(*) FROM order_intents WHERE action = 'close_position'"
        )
        == 1
    )
    # forged or edited contexts are refused
    r = await api.c.post(f"{URL}/action", json={"context": {"t": close["t"][:-3] + "abc"}})
    assert "not valid" in r.json()["ephemeral_text"]


async def test_dialog_and_size_zero(world):
    api = world
    r = await api.c.post(f"{URL}/command", **slash("entry btc", command="/trend", token="tok1"))
    place = r.json()["attachments"][0]["actions"][0]["integration"]["context"]
    await api.c.post(f"{URL}/action", json={"context": place, "trigger_id": "t"})
    sid = await api.c.post(f"{URL}/action", json={"context": place})
    tok = await api.app.state.core.bus.redis.keys("*mm:pending:*")
    state = (await api.app.state.core.bus.redis.get(tok[0])).decode()
    r = await api.c.post(f"{URL}/dialog", json={"state": state, "submission": {"code": "1"}})
    assert r.json()["errors"]["code"].startswith("wrong")
    await LimitStore(api.pool).set("default_order_size", 0, actor="test", scope="BTCUSD")
    r = await api.c.post(
        f"{URL}/dialog", json={"state": state, "submission": {"code": await api.code()}}
    )
    assert r.json() == {} and sid
    assert await api.pool.fetchval("SELECT count(*) FROM order_intents") == 0
    ann = [d for _, k, d in await api.app.state.core.bus.read(ALERTS) if k == "setup.order"]
    assert "Default order size" in ann[-1]["result"]
    r = await api.c.post(f"{URL}/command", **slash("btc", command="/close"))
    assert "Close BTCUSD" in r.json()["text"]


async def test_setups_agent_posts_once(world):
    from engine.agents.setups import SetupsAgent

    bus = world.app.state.core.bus
    agent = SetupsAgent(world.pool, bus, ["BTCUSD"], "http://api:8000/x", per_hour=4)
    assert await agent.check("BTCUSD") is not None
    assert await agent.check("BTCUSD") is None  # same side within 20 min
    posts = [d for _, k, d in await bus.read(ALERTS) if k == "setup"]
    assert len(posts) == 1 and posts[0]["size"] == 7
    assert [a["name"] for a in posts[0]["mm_actions"]] == ["Place order", "Skip"]


async def test_deploy_from_mattermost(world):
    api = world
    r = await api.c.post(f"{URL}/command", **slash("", command="/deploy"))
    assert "never reported" in r.json()["text"]
    sha_new, sha_head = "c" * 40, "b" * 40
    await api.pool.execute(
        "INSERT INTO deploy_state (id, head, origin_main, pending, recent)"
        " VALUES (1, $1, $2, $3::jsonb, $4::jsonb)",
        sha_head,
        sha_new,
        jsonx.dumps([{"sha": sha_new, "subject": "new things", "ci": "success"}]).decode(),
        jsonx.dumps([{"sha": sha_head, "subject": "running"}]).decode(),
    )
    r = await api.c.post(f"{URL}/command", **slash("", command="/deploy"))
    att = r.json()["attachments"][0]
    assert "new things" in att["text"] and "online" in att["text"]
    # GitHub cannot be read: said plainly, never "runs the latest commit"
    await api.pool.execute("UPDATE deploy_state SET fetch_error = 'Permission denied (publickey)'")
    t = (await api.c.post(f"{URL}/command", **slash("", command="/deploy"))).json()
    t = t["attachments"][0]["text"]
    assert "Cannot read GitHub" in t and "publickey" in t and "latest commit" not in t
    await api.pool.execute("UPDATE deploy_state SET fetch_error = NULL")
    deploy = att["actions"][0]["integration"]["context"]
    r = await api.c.post(f"{URL}/action", json={"context": deploy, "trigger_id": "t"})
    assert "/deploy confirm" in r.json()["ephemeral_text"]  # dialog cannot open in tests
    r = await api.c.post(f"{URL}/command", **slash("confirm 000000", command="/deploy"))
    assert "Not deployed: wrong" in r.json()["text"]
    assert await api.pool.fetchval("SELECT count(*) FROM deploy_requests") == 0
    r = await api.c.post(
        f"{URL}/command", **slash(f"confirm {await api.code()}", command="/deploy")
    )
    assert "queued" in r.json()["text"]
    row = await api.pool.fetchrow("SELECT kind, target, requested_by FROM deploy_requests")
    assert row["target"] == sha_new and row["requested_by"] == "mattermost:vijay"
    # a second deploy while one waits is refused, through the same rule as the app
    await api.c.post(f"{URL}/action", json={"context": deploy, "trigger_id": "t"})
    r = await api.c.post(
        f"{URL}/command", **slash(f"confirm {await api.code()}", command="/deploy")
    )
    assert "already waiting" in r.json()["text"]


async def test_the_alerts_picture(world, bus):
    """Only a link the server signed draws a picture, with no login, from candles before it."""
    import time

    from engine.common import alertchart
    from engine.common.mmactions import action_key

    api = world
    d = {"s": "BTCUSD", "m": 3, "t": int(time.time()) - 3600, "d": "BUY", "c": "BUY",
         "e": 53_000.0, "x": 52_900.0, "a": 53_200.0}  # fmt: skip
    got = await alertchart.bars(api.pool, d)
    assert len(got) > 60 and all(b.time < d["t"] for b in got)
    tok = alertchart.token(await action_key(bus), d)
    r = await api.c.get(f"{URL}/chart/{tok}.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.content.startswith(b"\x89PNG")
    assert (await api.c.get(f"{URL}/chart/A{tok}.png")).status_code == 404

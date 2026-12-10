"""Alert agent: severity routing, dedupe, alert_log, account events, agent-down, Healthchecks."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import orjson

from engine.agents.alerts.agent import AlertAgent
from engine.agents.alerts.channels import Alert, Healthchecks, Mattermost, Ntfy, WebPush
from engine.common.config import Settings


class Rec:
    def __init__(self, result="sent"):
        self.got: list[Alert] = []
        self.result = result

    async def send(self, a):
        self.got.append(a)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class HC:
    def __init__(self):
        self.pings: list[bool] = []

    async def ping(self, ok, body=""):
        self.pings.append(ok)
        return "sent"


def make(pool, bus, **kw):
    ch = {"mattermost": Rec(), "webpush": Rec(), "ntfy": Rec(), "healthchecks": HC()}
    agent = AlertAgent(pool, bus, **ch, **kw)
    return agent, ch


async def test_routing_by_severity_and_alert_log(pg_pool, bus):
    agent, ch = make(pg_pool, bus)
    await agent.handle(
        "acct.fills",
        "fill",
        {"fill_id": "1", "symbol": "BTCUSD", "side": "buy", "size": "1", "price": "50000"},
    )
    await agent.handle(
        "trade.outcomes",
        "intent",
        {"intent_id": "x", "status": "rejected", "reason": "max_order_size"},
    )
    await agent.handle("alerts", "kill.manual", {"severity": "critical", "by": "user:vijay"})
    assert [a.kind for a in ch["mattermost"].got] == ["fill", "risk.rejected", "kill.manual"]
    assert [a.kind for a in ch["webpush"].got] == ["risk.rejected", "kill.manual"]
    assert [a.kind for a in ch["ntfy"].got] == ["risk.rejected", "kill.manual"]
    assert ch["ntfy"].got[-1].title == "KILL SWITCH activated by user:vijay"
    rows = await pg_pool.fetch("SELECT severity, kind, channels FROM alert_log ORDER BY id")
    assert [(r["severity"], r["kind"]) for r in rows] == [
        ("info", "fill"),
        ("important", "risk.rejected"),
        ("critical", "kill.manual"),
    ]
    assert orjson.loads(rows[2]["channels"]) == {
        "mattermost": "sent",
        "webpush": "sent",
        "ntfy": "sent",
    }


async def test_channel_failure_is_isolated_and_logged(pg_pool, bus):
    agent, ch = make(pg_pool, bus)
    ch["mattermost"].result = RuntimeError("boom")
    await agent.handle("alerts", "recon.mismatch", {"agent": "reconciliation"})
    assert len(ch["ntfy"].got) == 1
    chans = orjson.loads(await pg_pool.fetchval("SELECT channels FROM alert_log"))
    assert chans["mattermost"] == "error: RuntimeError" and chans["ntfy"] == "sent"


async def test_dedupe(pg_pool, bus):
    agent, ch = make(pg_pool, bus, dedupe_s=60)
    for _ in range(3):
        await agent.handle("alerts", "recon.mismatch", {"agent": "reconciliation"})
    await agent.handle("alerts", "kill.auto", {"agent": "reconciliation"})
    assert [a.kind for a in ch["ntfy"].got] == ["recon.mismatch", "kill.auto"]
    assert agent.stats["suppressed"] == 2


async def test_positions_open_close_and_liquidation_risk(pg_pool, bus):
    agent, ch = make(pg_pool, bus)
    await pg_pool.execute(
        "INSERT INTO mark_prices (ts, symbol, price) VALUES ($1,'BTCUSD',$2)",
        datetime.now(UTC),
        Decimal("50000"),
    )
    await agent.handle(
        "acct.positions",
        "position_update",
        {"symbol": "BTCUSD", "size": "5", "entry_price": "50000", "liquidation_price": "48000"},
    )  # 4% away < 5% limit
    await agent.handle(
        "acct.positions",
        "position_update",
        {"symbol": "BTCUSD", "size": "0", "liquidation_price": None},
    )
    kinds = [a.kind for a in ch["mattermost"].got]
    assert kinds == ["position.opened", "liquidation.risk", "position.closed"]
    assert [a.kind for a in ch["ntfy"].got] == kinds  # important + critical both reach ntfy


async def test_forced_liquidation_fill_is_critical(pg_pool, bus):
    agent, ch = make(pg_pool, bus)
    await agent.handle(
        "acct.fills",
        "fill",
        {
            "fill_id": "9",
            "symbol": "BTCUSD",
            "side": "sell",
            "size": "5",
            "price": "1",
            "reason": "liquidation",
        },
    )
    assert ch["ntfy"].got[0].title.startswith("FORCED LIQUIDATION")


async def test_agent_down_and_recovered_and_healthchecks(pg_pool, bus):
    agent, ch = make(pg_pool, bus, agent_down_s=0.2)
    await agent.check_agents()  # nothing ever seen: no alert
    await bus.heartbeat("risk", {"ok": True}, ttl_s=1)
    await agent.check_agents()
    await agent.ping_healthchecks()
    await bus.redis.delete(bus._s("health:risk"))
    await asyncio.sleep(0.25)
    await agent.check_agents()
    await agent.check_agents()  # still down: alerted once
    await agent.ping_healthchecks()
    await bus.heartbeat("risk", {"ok": True}, ttl_s=1)
    await agent.check_agents()
    assert [a.kind for a in ch["mattermost"].got] == ["agent.down", "agent.recovered"]
    assert [a.kind for a in ch["ntfy"].got] == ["agent.down", "agent.recovered"]
    assert ch["healthchecks"].pings == [True, False]


async def test_consumes_bus_end_to_end(pg_pool, bus):
    agent, ch = make(pg_pool, bus, health_interval_s=0.1)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.2)
    await bus.publish_json("alerts", "auth.new_device", {"severity": "critical", "user": "v"})
    for _ in range(50):
        if agent.stats["sent"]:
            break
        await asyncio.sleep(0.05)
    agent.stop()
    await task
    assert ch["ntfy"].got[0].title == "New device login: v"
    assert agent.stats["sent"] == 1 and (await bus.health("alerts"))["agent"] == "alerts"


# ------------------------------------------------------------------ real channel adapters


def mock_http(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_mattermost_ntfy_healthchecks_requests():
    seen: list[httpx.Request] = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"ok": True})

    s = Settings(
        mattermost_webhook_url="https://chat.example/hooks/abc",
        ntfy_topic="delta-topic",
        ntfy_token="tk_x",
        healthchecks_url="https://hc-ping.com/uuid",
    )
    a = Alert("critical", "kill.manual", "KILL", "body", {})
    async with mock_http(handler) as http:
        assert await Mattermost(s, http).send(a) == "sent"
        assert await Ntfy(s, http).send(a) == "sent"
        assert await Healthchecks(s, http).ping(False, "down: risk") == "sent"
    tg, po, hc = seen
    assert str(tg.url) == "https://chat.example/hooks/abc"
    body = orjson.loads(tg.content)["text"]
    assert body.startswith(":rotating_light: **CRITICAL** **KILL**") and body.endswith("body")
    assert str(po.url) == "https://ntfy.sh" and po.headers["authorization"] == "Bearer tk_x"
    msg = orjson.loads(po.content)
    assert msg["topic"] == "delta-topic" and msg["priority"] == 5 and msg["title"] == "KILL"
    assert str(hc.url) == "https://hc-ping.com/uuid/fail"


async def test_channel_errors_never_leak_token_and_unconfigured_skips(pg_pool):
    s = Settings(mattermost_webhook_url="https://chat.example/hooks/SECRET")
    a = Alert("info", "fill", "t", "b", {})
    async with mock_http(lambda r: httpx.Response(401)) as http:
        res = await Mattermost(s, http).send(a)
        assert res == "error: HTTP 401" and "SECRET" not in res
        assert (await Ntfy(Settings(), http).send(a)).startswith("skipped")
        r = await Ntfy(Settings(ntfy_topic="t"), http).send(a)
        assert r == "error: HTTP 401"
        assert (await Healthchecks(Settings(), http).ping(True)).startswith("skipped")
    assert (await WebPush(Settings(), pg_pool).send(a)).startswith("skipped")


async def test_webpush_sends_and_prunes_gone_subscriptions(pg_pool, monkeypatch):
    from api.admin import vapid_keys

    priv, pub = vapid_keys()
    s = Settings(vapid_private_key=priv, vapid_public_key=pub)
    uid = await pg_pool.fetchval(
        "INSERT INTO users (username, totp_secret) VALUES ('u', 'x') RETURNING id"
    )
    for ep in ("https://push.example/ok", "https://push.example/gone"):
        await pg_pool.execute(
            "INSERT INTO push_subscriptions (endpoint, user_id, keys)"
            ' VALUES ($1, $2, \'{"p256dh": "a", "auth": "b"}\')',
            ep,
            uid,
        )
    calls = []

    class Gone(Exception):
        response = httpx.Response(410)

    def fake_push(self, info, payload, severity):
        calls.append((info["endpoint"], orjson.loads(payload)["title"]))
        if info["endpoint"].endswith("gone"):
            raise Gone()

    monkeypatch.setattr(WebPush, "_push", fake_push)
    res = await WebPush(s, pg_pool).send(Alert("important", "k", "T", "b", {}))
    assert res == "sent 1/2; error: gone"
    assert sorted(calls) == [("https://push.example/gone", "T"), ("https://push.example/ok", "T")]
    assert await pg_pool.fetchval("SELECT count(*) FROM push_subscriptions") == 1

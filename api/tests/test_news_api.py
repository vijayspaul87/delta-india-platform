"""News agent cycle (feeds faked) -> news_items -> GET /news; major items alert once."""

import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx

from engine.agents.news import NewsAgent
from engine.common.trading.streams import ALERTS


def rss(*items: tuple[str, str, datetime]) -> bytes:
    body = "".join(
        f"<item><title>{t}</title><link>{link}</link><pubDate>{format_datetime(d)}</pubDate></item>"
        for t, link, d in items
    )
    return f"<rss><channel>{body}</channel></rss>".encode()


async def test_cycle_and_api(api):
    now = datetime.now(UTC)
    feeds = {
        "https://c.test/rss": rss(
            ("Bitcoin crashes after Fed rate hike as ETF outflows mount", "https://c.test/1", now),
            ("Ethereum upgrade date set", "https://c.test/2", now),
            ("Some altcoin listed", "https://c.test/3", now),
            ("Old bitcoin crash story", "https://c.test/4", now - timedelta(days=5)),
        ),
        "https://w.test/rss": rss(("Royal wedding", "https://w.test/1", now)),
        "https://bad.test/rss": b"not xml",
    }

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=feeds[str(req.url)])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        agent = NewsAgent(api.pool, api.app.state.core.bus, http, [
            ("C", "crypto", "https://c.test/rss"), ("W", "world", "https://w.test/rss"),
            ("B", "world", "https://bad.test/rss")])  # fmt: skip
        await agent.cycle()
        await agent.cycle()  # same items again: nothing new, no repeat alert
    assert agent.stats["feeds_failed"] == 2 and agent.stats["stored"] == 2
    alerts = [d for _, k, d in await api.app.state.core.bus.read(ALERTS) if k == "news.major"]
    assert len(alerts) == 1 and alerts[0]["link"] == "https://c.test/1"

    await api.create_user()
    await api.login()
    r = await api.req("GET", "/news")
    assert r.status_code == 200
    got = r.json()
    assert [x["link"] for x in got] == ["https://c.test/1", "https://c.test/2"]
    assert got[0]["level"] == "major" and got[0]["topic"] == "crypto" and got[0]["terms"]
    assert (await api.req("GET", "/news?major_only=true")).json()[0]["link"] == "https://c.test/1"
    assert (await api.req("GET", "/news?topic=forex")).json() == []
    crit = (await api.req("GET", "/news?critical_only=true")).json()
    assert [x["link"] for x in crit] == ["https://c.test/1"] and crit[0]["critical"] is True
    assert got[1]["critical"] is False


async def test_calendar_alerts_and_api(api):
    from engine.agents.news.calendar import Calendar

    now = datetime.now(UTC).replace(second=0, microsecond=0)
    at = now + timedelta(minutes=30)
    feed = (
        f'[{{"title":"CPI m/m","country":"USD","date":"{at.isoformat()}","impact":"High",'
        f'"forecast":"0.3%","previous":"0.2%"}}]'
    ).encode()

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=feed)

    bus = api.app.state.core.bus
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        cal = Calendar(api.pool, bus, http, url="https://cal.test/w.json", btc_move_pct=0)
        assert await cal.refresh() == 1
        assert await cal.refresh() == 1  # upsert, no duplicate
        assert await cal.send_due(now) == 1
        assert await cal.send_due(now) == 0  # each stage once
        assert await cal.send_due(at - timedelta(minutes=5)) == 1
        assert await cal.send_due(at + timedelta(seconds=5)) == 1
        assert await cal.send_due(at + timedelta(minutes=1)) == 0
    got = [d for _, k, d in await bus.read(ALERTS) if k == "econ.event"]
    assert [d["stage"] for d in got] == ["30m", "5m", "now"]
    assert "CPI m/m" in got[0]["title"] and "forecast 0.3%" in got[0]["events"]

    await api.create_user()
    await api.login()
    r = await api.req("GET", "/news/calendar")
    assert r.status_code == 200 and [e["title"] for e in r.json()] == ["CPI m/m"]


async def test_btc_move_alert(api):
    from engine.agents.news.calendar import Calendar

    now = datetime.now(UTC).replace(second=0, microsecond=0)
    for i, px in enumerate(("100000", "100400", "101300")):
        await api.pool.execute(
            "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
            " VALUES ('BTCUSD','1m',false,$1,$2,$2,$2,$2,'test')",
            now - timedelta(minutes=10 - i * 5),
            px,
        )
    bus = api.app.state.core.bus
    cal = Calendar(api.pool, bus, None, url="", btc_move_pct=1.0)
    assert round(await cal.check_btc() or 0, 2) == 1.3
    assert await cal.check_btc() is None  # cooldown
    [d] = [d for _, k, d in await bus.read(ALERTS) if k == "btc.move"]
    assert d["title"].startswith("BTC up +1.30% in 15 min")


async def test_btc_alerts_use_own_channel() -> None:
    from engine.agents.alerts.channels import Alert, Mattermost
    from engine.common.config import Settings

    seen: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(str(req.url))
        return httpx.Response(200)

    s = Settings(mattermost_webhook_url="https://mm.test/main",
                 mattermost_btc_webhook_url="https://mm.test/btc")  # fmt: skip
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        mm = Mattermost(s, http)
        for kind in ("btc.move", "econ.event", "fill"):
            assert await mm.send(Alert("important", kind, "t", "", {})) == "sent"
    assert seen == ["https://mm.test/btc", "https://mm.test/btc", "https://mm.test/main"]


async def test_btc_alerts_to_channel_by_name() -> None:
    from engine.agents.alerts.channels import Alert, Mattermost
    from engine.common.config import Settings

    sent: list[tuple[str, object]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        sent.append((str(req.url), json.loads(req.content).get("channel")))
        return httpx.Response(200)

    s = Settings(
        mattermost_webhook_url="https://mm.test/main", mattermost_btc_channel="~btcupdates"
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        mm = Mattermost(s, http)
        await mm.send(Alert("important", "btc.move", "t", "", {}))
        await mm.send(Alert("important", "fill", "t", "", {}))
    assert sent == [("https://mm.test/main", "btcupdates"), ("https://mm.test/main", None)]


async def test_trade_ideas_use_their_own_channel() -> None:
    from engine.agents.alerts.channels import Alert, Mattermost
    from engine.common.config import Settings

    seen: list[tuple[str, object]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((str(req.url), json.loads(req.content).get("channel")))
        return httpx.Response(200)

    s = Settings(mattermost_webhook_url="https://mm.test/main",
                 mattermost_btc_webhook_url="https://mm.test/btc",
                 mattermost_ideas_webhook_url="https://mm.test/ideas",
                 mattermost_ideas_channel="btc-missed-ideas")  # fmt: skip
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        mm = Mattermost(s, http)
        for kind in ("signal.near", "signal.reversal", "signal.retest", "signal.zone",
                     "signal.failed", "signal.confluence", "signal.ob", "btc.move",
                     "fill"):  # fmt: skip
            await mm.send(Alert("info", kind, "t", "", {}))
    assert seen == [
        ("https://mm.test/ideas", "btc-missed-ideas"),  # near misses: their own channel
        ("https://mm.test/ideas", "btc-missed-ideas"),  # trend reversals too
        ("https://mm.test/ideas", "btc-missed-ideas"),  # and their retests
        ("https://mm.test/ideas", "btc-missed-ideas"),  # zone breaks
        ("https://mm.test/ideas", "btc-missed-ideas"),  # failed reversals
        ("https://mm.test/ideas", "btc-missed-ideas"),  # confluence ideas
        ("https://mm.test/btc", None),  # full OB ideas: with the BTC alerts
        ("https://mm.test/btc", None),
        ("https://mm.test/main", None),
    ]
    # only the channel name set: through the main webhook, to that channel
    seen.clear()
    s2 = Settings(mattermost_webhook_url="https://mm.test/main",
                  mattermost_ideas_channel="btc-missed-ideas")  # fmt: skip
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await Mattermost(s2, http).send(Alert("info", "signal.near", "t", "", {}))
    assert seen == [("https://mm.test/main", "btc-missed-ideas")]

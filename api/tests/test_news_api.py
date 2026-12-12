"""News agent cycle (feeds faked) -> news_items -> GET /news; major items alert once."""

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

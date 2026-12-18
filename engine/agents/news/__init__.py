"""Market news feed: headlines that may move BTC and ETH, for the Dashboard.

Crypto first, then forex / macro (Fed, dollar, rates) and major world events (risk-off).
Polls public RSS / Atom feeds (NEWS_FEEDS), scores each headline with a keyword list, stores
the notable and major ones in `news_items`, and sends new major ones to the ALERTS stream (so
they reach Mattermost / the phone). No keys, no trading: read-only for everything else.

Scoring is deliberately simple and explainable: each matched term adds its weight; the
Dashboard shows the matched terms. major >= MAJOR, notable >= NOTABLE, the rest is dropped.
"""

from __future__ import annotations

import hashlib
import html
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any

import httpx
from defusedxml import ElementTree

from engine.common.bus import RedisBus
from engine.common.trading.streams import ALERTS

log = logging.getLogger("news")
AGENT = "news"
NOTABLE, MAJOR = 3, 5
# Critical: strong enough to interrupt you (Dashboard, Mattermost, app pop-up).
CRITICAL = 8
MAX_BYTES = 3_000_000
ATOM = "{http://www.w3.org/2005/Atom}"

# topic -> {term regex (matched on lower-cased title + summary): weight}
TERMS: dict[str, dict[str, int]] = {
    "crypto": {
        r"\bbitcoin\b|\bbtc\b": 3,
        r"\bethereum\b|\beth\b|\bether\b": 3,
        r"\bcrypto(?:currenc(?:y|ies))?\b": 1,
        r"\bstablecoins?\b|\btether\b|\busdt\b": 1,
        r"\betfs?\b": 2,
        r"\bsec\b": 1,
        r"\bliquidat": 2,
        r"\bhalving\b": 2,
        r"\bexchange hack|\bhack(?:ed|ers?)\b|\bexploit": 2,
        r"\boutage\b": 1,
        r"\bbinance\b|\bcoinbase\b|\bdelta exchange\b": 1,
        r"\bcrypto ban|\bbans? crypto": 3,
        r"\bregulat": 1,
        r"\ball-time high\b|\brecord high\b": 2,
        r"\bcrash": 2,
        r"\bplunge|\bplummet|\bsurge|\bsoar": 1,
        r"\bwhales?\b": 1,
        r"\bfunding rates?\b": 1,
        r"\btds\b|\bcrypto tax": 2,
    },
    "forex": {
        r"\bfederal reserve\b|\bfed\b|\bfomc\b|\bpowell\b": 2,
        r"\becb\b|\bboj\b|\bbank of japan\b|\bbank of england\b|\bboe\b|\brbi\b": 2,
        r"\brate (?:cut|hike|decision)s?\b": 3,
        r"\binterest rates?\b": 1,
        r"\binflation\b|\bcpi\b|\bpce\b": 2,
        r"\bnonfarm|\bpayrolls\b|\bnfp\b": 2,
        r"\bgdp\b|\brecession\b": 1,
        r"\bdollar\b|\busd\b|\bdxy\b": 1,
        r"\beur/?usd\b|\busd/?jpy\b|\bgbp/?usd\b|\busd/?inr\b": 2,
        r"\beuro\b|\byen\b|\bpound\b|\bsterling\b|\brupee\b|\byuan\b": 1,
        r"\bintervention\b|\bdevalu": 3,
        r"\btreasury yields?\b|\bbond yields?\b": 1,
        r"\btariffs?\b|\btrade war\b": 2,
        r"\boil prices?\b|\bopec\b": 1,
    },
    "world": {
        r"\bwar\b": 3,
        r"\binva(?:sion|des?|ded)\b": 3,
        r"\bmissiles?\b": 3,
        r"\bair ?strikes?\b": 3,
        r"\bnuclear\b": 3,
        r"\bcoup\b": 3,
        r"\bmartial law\b": 3,
        r"\bblockade\b": 3,
        r"\bterror(?:ist)? attack": 3,
        r"\bstate of emergency\b": 3,
        r"\bsanctions?\b": 2,
        r"\bembargo\b": 2,
        r"\bescalat": 2,
        r"\bceasefire\b": 2,
        r"\bdebt default\b|\bdefaults? on\b": 3,
        r"\bbank (?:run|collapse|failure)\b": 3,
        r"\bstrait of hormuz\b|\bred sea\b": 2,
        r"\btaiwan\b": 1,
        r"\bchina\b": 1,
        r"\brussia\b|\bukraine\b": 1,
        r"\biran\b|\bisrael\b|\bgaza\b": 1,
        r"\bnorth korea\b": 1,
        r"\bindia\b|\bpakistan\b": 1,
    },
}
_COMPILED = [(topic, re.compile(t), w, t) for topic, ts in TERMS.items() for t, w in ts.items()]
TOPICS = tuple(TERMS)

# "Name|topic|https://url": items from a crypto / forex feed count as that topic and need only
# NOTABLE_TOPIC points; world feeds need a stronger signal (NOTABLE).
DEFAULT_FEEDS = (
    "CoinDesk|crypto|https://www.coindesk.com/arc/outboundfeeds/rss/,"
    "Cointelegraph|crypto|https://cointelegraph.com/rss,"
    "Decrypt|crypto|https://decrypt.co/feed,"
    "FXStreet|forex|https://www.fxstreet.com/rss/news,"
    "ForexLive|forex|https://www.forexlive.com/feed,"
    "BBC World|world|https://feeds.bbci.co.uk/news/world/rss.xml"
)
NOTABLE_TOPIC = 2


def parse_feeds(spec: str) -> list[tuple[str, str, str]]:
    """'Name|topic|https://url,...' -> [(name, topic, url)]; https only, known topics."""
    out = []
    for part in spec.split(","):
        bits = [b.strip() for b in part.split("|")]
        if len(bits) == 3 and bits[0] and bits[1] in TOPICS and bits[2].startswith("https://"):
            out.append((bits[0], bits[1], bits[2]))
    return out


def _label(term: str) -> str:
    """Readable name of a term pattern (first alternative, no regex syntax)."""
    first = term.split("|")[0]
    return re.sub(r"\\b|\(\?:|[()?\\]|\[.*?\]|s\?$", "", first).replace(" ?", " ").strip()


def score(text: str, feed_topic: str = "world") -> tuple[int, str, list[str]]:
    """Points, topic and matched terms. Topic: the feed's own (crypto / forex), unless the
    headline scores more on another topic; for world feeds the strongest topic."""
    t = text.lower()
    by: dict[str, int] = dict.fromkeys(TOPICS, 0)
    hits = []
    for topic, rx, w, term in _COMPILED:
        if rx.search(t):
            by[topic] += w
            hits.append(_label(term))
    best = max(by, key=lambda k: by[k])
    topic = feed_topic if feed_topic != "world" and by[feed_topic] >= by[best] else best
    if by[best] == 0:
        topic = feed_topic
    return sum(by.values()), topic, hits


# Plain-English reasons, by matched term (label substrings), most important first. What the
# owner trades: BTC and gold, so every line says what it tends to do to those two.
WHY: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("rate cut", "rate hike", "rate decision", "federal reserve", "ecb", "interest rate"),
        "A central bank is moving interest rates. Higher rates make cash and bonds pay more, so"
        " money tends to leave risky assets: BTC often falls on hikes and rises on cuts; gold"
        " usually likes cuts.",
    ),
    (
        ("inflation", "nonfarm", "payrolls", "gdp"),
        "Big economic data changes what traders expect the Fed to do next, so BTC and gold can"
        " jump either way within minutes of the number.",
    ),
    (
        ("dollar", "eur/usd", "euro", "intervention"),
        "Currency moves shift the US dollar. A stronger dollar usually pushes BTC and gold down;"
        " a weaker dollar helps both.",
    ),
    (
        ("treasury yield", "tariff", "oil price"),
        "Rising yields, tariffs or oil prices tighten money and raise costs: usually bad for BTC,"
        " often good for gold as a safe haven.",
    ),
    (
        (
            "war",
            "inva",
            "missile",
            "air strike",
            "nuclear",
            "coup",
            "martial law",
            "blockade",
            "terror",
            "state of emergency",
            "sanction",
            "embargo",
            "escalat",
            "strait of hormuz",
        ),
        "A conflict or political shock makes traders nervous: gold usually rises as a safe haven,"
        " BTC often drops first and stays volatile.",
    ),
    (
        ("debt default", "bank run"),
        "A financial-system scare: expect big swings; gold tends to gain, BTC can move hard"
        " either way.",
    ),
    (
        ("etf", "halving", "all-time high"),
        "Direct news on bitcoin demand: it can start a strong move in BTC.",
    ),
    (
        ("liquidat", "crash", "exchange hack", "hack", "outage", "crypto ban", "regulat", "sec"),
        "Bad news for the crypto market itself (losses, hacks or rules): BTC can drop fast;"
        " check your stops.",
    ),
    (
        ("ceasefire",),
        "A conflict is easing: gold may give back its safe-haven gains and BTC often recovers.",
    ),
    (
        ("china", "russia", "iran", "taiwan", "north korea", "india"),
        "Tension involving a major country: a surprise can send gold up and BTC down quickly.",
    ),
    (
        (
            "bitcoin",
            "ethereum",
            "cryptocurrency",
            "stablecoin",
            "whale",
            "funding rate",
            "binance",
            "tds",
            "plunge",
        ),
        "News about the crypto market itself: it can move BTC directly.",
    ),
)


def explain(terms: list[str]) -> str:
    """Why a headline matters for BTC and gold, in plain words (at most two reasons)."""
    out: list[str] = []
    for keys, text in WHY:
        if any(k in t for t in terms for k in keys) and text not in out:
            out.append(text)
    if not out:
        return "It matched market-moving words; watch BTC and gold for a sudden move."
    return " ".join(out[:2])


def level(points: int, feed_topic: str = "world") -> str | None:
    notable = NOTABLE if feed_topic == "world" else NOTABLE_TOPIC
    return "major" if points >= MAJOR else "notable" if points >= notable else None


def _text(v: str | None) -> str:
    v = re.sub(r"<[^>]+>", " ", html.unescape(v or ""))
    return re.sub(r"\s+", " ", v).strip()


def _date(v: str | None) -> datetime | None:
    if not v:
        return None
    v = v.strip()
    try:
        d = parsedate_to_datetime(v)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


@dataclass
class Item:
    source: str
    topic: str
    title: str
    link: str
    summary: str
    published_at: datetime

    @property
    def id(self) -> str:
        return hashlib.sha1((self.link or self.title).encode(), usedforsecurity=False).hexdigest()


def parse(
    source: str, body: bytes, topic: str = "world", now: datetime | None = None
) -> list[Item]:
    """RSS 2.0 or Atom -> items (no DTDs or entities: defusedxml)."""
    now = now or datetime.now(UTC)
    root = ElementTree.fromstring(body)
    items = []
    for e in root.iter("item"):
        items.append(
            Item(
                source,
                topic,
                _text(e.findtext("title")),
                (e.findtext("link") or "").strip(),
                _text(e.findtext("description"))[:400],
                _date(e.findtext("pubDate")) or now,
            )
        )
    for e in root.iter(f"{ATOM}entry"):
        link = ""
        for ln in e.findall(f"{ATOM}link"):
            if ln.get("rel", "alternate") == "alternate":
                link = ln.get("href", "")
                break
        when = _date(e.findtext(f"{ATOM}published") or e.findtext(f"{ATOM}updated"))
        items.append(
            Item(
                source,
                topic,
                _text(e.findtext(f"{ATOM}title")),
                link.strip(),
                _text(e.findtext(f"{ATOM}summary"))[:400],
                when or now,
            )
        )
    return [i for i in items if i.title and i.link.startswith(("https://", "http://"))]


@dataclass
class NewsAgent:
    pool: Any
    bus: RedisBus
    http: httpx.AsyncClient
    feeds: list[tuple[str, str, str]]
    poll_s: float = 300
    alert_max_per_hour: int = 6
    critical_score: int = CRITICAL
    keep_days: int = 30
    stats: dict[str, Any] = field(
        default_factory=lambda: {
            "cycles": 0,
            "feeds_ok": 0,
            "feeds_failed": 0,
            "stored": 0,
            "majors": 0,
            "alerts": 0,
            "errors": 0,
        }
    )
    _alerted: list[float] = field(default_factory=list)
    _stop: bool = False
    calendar: Any = None  # engine.agents.news.calendar.Calendar (economic calendar, BTC moves)

    async def fetch(self, name: str, topic: str, url: str) -> list[Item]:
        r = await self.http.get(url, headers={"User-Agent": "TradeArena news reader"})
        r.raise_for_status()
        if len(r.content) > MAX_BYTES:
            raise ValueError(f"{name}: feed larger than {MAX_BYTES} bytes")
        return parse(name, r.content, topic)

    async def store(self, item: Item, points: int, topic: str, lvl: str, terms: list[str]) -> bool:
        new = await self.pool.fetchval(
            "INSERT INTO news_items (id, source, title, link, summary, published_at, score,"
            " level, terms, topic) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)"
            " ON CONFLICT (id) DO NOTHING"
            " RETURNING true",
            item.id,
            item.source,
            item.title[:500],
            item.link[:1000],
            item.summary,
            item.published_at,
            points,
            lvl,
            terms,
            topic,
        )
        return bool(new)

    async def alert(self, item: Item, points: int, topic: str, terms: list[str]) -> None:
        now = time.time()
        self._alerted = [t for t in self._alerted if now - t < 3600]
        if len(self._alerted) >= self.alert_max_per_hour:
            return
        self._alerted.append(now)
        self.stats["alerts"] += 1
        await self.bus.publish_json(
            ALERTS,
            "news.major",
            {
                "severity": "important",
                "title": f"{topic.capitalize()}: {item.title[:150]}",
                "agent": f"news:{item.id[:12]}",
                "critical": True,
                "source": item.source,
                "link": item.link,
                "topic": topic,
                "why": explain(terms),
                "terms": ", ".join(terms),
                "score": points,
            },
        )

    async def cycle(self) -> None:
        now = datetime.now(UTC)
        for name, feed_topic, url in self.feeds:
            try:
                items = await self.fetch(name, feed_topic, url)
                self.stats["feeds_ok"] += 1
            except Exception as e:  # one bad feed must not stop the others
                self.stats["feeds_failed"] += 1
                log.warning("feed failed", extra={"feed": name, "error": str(e)[:200]})
                continue
            for it in items:
                if it.published_at < now - timedelta(days=2):
                    continue
                points, topic, terms = score(f"{it.title}. {it.summary}", feed_topic)
                lvl = level(points, feed_topic)
                if lvl is None or not await self.store(it, points, topic, lvl, terms):
                    continue
                self.stats["stored"] += 1
                if lvl == "major":
                    self.stats["majors"] += 1
                if points >= self.critical_score and it.published_at > now - timedelta(hours=3):
                    self.stats["critical"] = self.stats.get("critical", 0) + 1
                    await self.alert(it, points, topic, terms)
        await self.pool.execute(
            "DELETE FROM news_items WHERE published_at < now() - make_interval(days => $1)",
            self.keep_days,
        )
        self.stats["cycles"] += 1

    def health(self) -> dict[str, Any]:
        return {"agent": AGENT, "ts": time.time(), "feeds": len(self.feeds), **self.stats}

    async def run(self) -> None:
        import asyncio

        next_at = 0.0
        while not self._stop:
            if time.monotonic() >= next_at:
                next_at = time.monotonic() + self.poll_s
                try:
                    await self.cycle()
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("news cycle failed")
            if self.calendar is not None:
                try:
                    await self.calendar.tick()
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("calendar check failed")
            await self.bus.heartbeat(AGENT, self.health(), ttl_s=90)
            await asyncio.sleep(20)

    def stop(self) -> None:
        self._stop = True

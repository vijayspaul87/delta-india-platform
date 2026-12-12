"""News feed: parsing (RSS, Atom, hostile XML), scoring for BTC / ETH relevance."""

from datetime import UTC, datetime

import pytest
from defusedxml import EntitiesForbidden

from engine.agents.news import DEFAULT_FEEDS, level, parse, parse_feeds, score

RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Bitcoin ETF sees record outflows</title><link>https://x.test/a</link>
<description>&lt;p&gt;Funds &amp;amp; flows&lt;/p&gt;</description>
<pubDate>Sat, 12 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title>No link</title></item>
</channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Fed signals rate cut</title>
<link rel="alternate" href="https://y.test/b"/><updated>2026-12-12T11:00:00Z</updated>
<summary>Dollar slips</summary></entry></feed>"""


def test_parse_rss_and_atom() -> None:
    [a] = parse("S", RSS, "crypto")
    assert (a.title, a.link, a.topic) == (
        "Bitcoin ETF sees record outflows",
        "https://x.test/a",
        "crypto",
    )
    assert a.summary == "Funds & flows"
    assert a.published_at == datetime(2026, 12, 12, 10, tzinfo=UTC)
    [b] = parse("S", ATOM, "forex")
    assert b.link == "https://y.test/b" and b.published_at.hour == 11
    assert len(a.id) == 40 and a.id != b.id


def test_hostile_xml_refused() -> None:
    bomb = b'<?xml version="1.0"?><!DOCTYPE r [<!ENTITY a "aaaa">]><rss>&a;</rss>'
    with pytest.raises(EntitiesForbidden):
        parse("S", bomb)


def test_scoring_favours_btc_eth() -> None:
    pts, topic, terms = score("Bitcoin ETF sees record outflows", "crypto")
    assert topic == "crypto" and pts >= 5 and level(pts, "crypto") == "major"
    assert "bitcoin" in terms
    pts, topic, _ = score("Fed signals rate cut as dollar slips", "forex")
    assert topic == "forex" and level(pts, "forex") == "major"
    # a bitcoin story on a forex feed is crypto
    assert score("Bitcoin rises with the dollar", "forex")[1] == "crypto"
    # world feed: weak signals dropped, strong ones kept
    assert level(score("Royal wedding in London")[0]) is None
    pts, topic, _ = score("Missile strikes near Strait of Hormuz as war fears grow")
    assert topic == "world" and level(pts) == "major"
    assert level(2, "crypto") == "notable" and level(2, "world") is None


def test_feeds_spec() -> None:
    feeds = parse_feeds(DEFAULT_FEEDS)
    assert {t for _, t, _ in feeds} == {"crypto", "forex", "world"}
    assert parse_feeds("A|crypto|http://insecure,B|bogus|https://x,C|forex|https://ok") == [
        ("C", "forex", "https://ok")
    ]

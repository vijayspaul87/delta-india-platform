"""One message per event: the alert agent holds an alert Jarvis comments on and sends it once,
with Jarvis's view; plain at once when Jarvis passes, plain after the wait when it is slow."""

import asyncio

from engine.agents.alerts.channels import Alert, Ntfy
from engine.agents.jarvis import JarvisAgent
from engine.common.trading.streams import ALERTS
from engine.tests.integration.test_alert_agent import make
from engine.tests.integration.test_jarvis_agent import FakeClaude, settings, text

LEVEL = {"title": "Gold at a strong level 3,656 (from below)", "symbol": "XAUTUSD",
         "severity": "info"}  # fmt: skip


async def feed(alerts, bus, after="0"):
    """Hand new ALERTS entries to the alert agent, as its consumer would; the last id."""
    last = after
    for eid, kind, data in await bus.read(ALERTS, after):
        await alerts.handle(ALERTS, kind, data, eid)
        last = eid
    return last


async def test_jarvis_view_goes_out_in_the_same_message(pg_pool, bus):
    alerts, ch = make(pg_pool, bus, jarvis_wait_s=90)
    fake = FakeClaude([[text("**Read:** a bounce. **If:** a 1h close above 3,660.")]])
    jarvis = JarvisAgent(settings(), pg_pool, bus, client=fake, block_ms=10)
    await bus.ensure_group(ALERTS, "jarvis")
    await bus.publish_json(ALERTS, "chart.level", LEVEL)
    last = await feed(alerts, bus)
    assert ch["mattermost"].got == []  # held for Jarvis's view

    await jarvis.cycle()  # thinks, posts jarvis.answer for that alert
    await feed(alerts, bus, last)
    got = ch["mattermost"].got
    assert len(got) == 1 and got[0].kind == "chart.level" and got[0].title == LEVEL["title"]
    assert got[0].payload["jarvis"].startswith("**Read:** a bounce")
    assert alerts._held == {}
    rows = await pg_pool.fetch("SELECT kind FROM alert_log")
    assert [r["kind"] for r in rows] == ["chart.level"]  # one message, not two


async def test_jarvis_passing_sends_the_plain_alert_at_once(pg_pool, bus):
    alerts, ch = make(pg_pool, bus, jarvis_wait_s=90)
    jarvis = JarvisAgent(settings(jarvis_cooldown_min=20), pg_pool, bus, client=FakeClaude([]))
    await bus.publish_json(ALERTS, "chart.level", LEVEL)
    await bus.publish_json(ALERTS, "chart.level", {**LEVEL, "title": "Gold again"})
    entries = await bus.read(ALERTS, "0")
    for eid, kind, data in entries:
        await alerts.handle(ALERTS, kind, data, eid)
        await jarvis.on_event(kind, data, eid)  # the 2nd is in the cooldown: jarvis.pass
    await feed(alerts, bus, entries[-1][0])
    assert [a.title for a in ch["mattermost"].got] == ["Gold again"]  # plain, not held
    assert list(alerts._held) == [entries[0][0]]  # the 1st still waits for its view


async def test_a_slow_or_missing_view_never_loses_the_alert(pg_pool, bus):
    alerts, ch = make(pg_pool, bus, jarvis_wait_s=0.05)
    await bus.publish_json(ALERTS, "chart.level", LEVEL)
    last = await feed(alerts, bus)
    await asyncio.sleep(0.1)
    await alerts.release_held()
    assert [a.title for a in ch["mattermost"].got] == [LEVEL["title"]]
    # the late view is still delivered (its own message), and kinds Jarvis ignores never wait
    late = {"title": "JARVIS · Chart", "note": "late", "for_alert": last}
    await bus.publish_json(ALERTS, "jarvis.answer", late)
    await bus.publish_json(ALERTS, "kill.manual", {"severity": "critical", "by": "user:vijay"})
    await feed(alerts, bus, last)
    assert [a.kind for a in ch["mattermost"].got] == ["chart.level", "jarvis.answer", "kill.manual"]


async def test_held_alerts_go_out_on_a_stop_and_wait_zero_is_the_old_way(pg_pool, bus):
    alerts, ch = make(pg_pool, bus, jarvis_wait_s=90)
    await bus.publish_json(ALERTS, "chart.level", LEVEL)
    await feed(alerts, bus)
    await alerts.release_held(force=True)
    assert len(ch["mattermost"].got) == 1
    old, ch2 = make(pg_pool, bus)  # jarvis_wait_s=0
    await feed(old, bus)
    assert len(ch2["mattermost"].got) == 1


def test_plain_text_channels_carry_the_view():
    from engine.agents.alerts.channels import _text

    a = Alert("info", "chart.level", "Gold", "price: 3656", {"jarvis": "a bounce"})
    assert _text(a) == (
        "No buy or sell suggested: this is only a price at a key level.\nprice: 3656"
        "\n\nJarvis: a bounce"
    )
    assert _text(Alert("info", "x", "t", "b", {})) == "b"
    assert Ntfy  # imported for the channel the text is for

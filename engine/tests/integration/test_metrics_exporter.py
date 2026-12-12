"""Metrics exporter: heartbeats and trading state rendered in Prometheus text format."""

import time

import httpx

from engine.agents.metrics import Metrics, collect, flatten
from engine.agents.metrics.__main__ import make_app


def test_flatten_and_render() -> None:
    h = {"ts": 1.0, "connected": True, "name": "x", "errs": {"a b": 2}, "stale": ["s"]}
    assert dict(flatten(h)) == {"ts": 1.0, "connected": 1.0, "errs.a_b": 2.0, "stale.count": 1.0}
    m = Metrics()
    m.add("x_total", 3, "help", kind="counter", k='a"b')
    m.add("x_total", None)
    m.add("y", True)
    assert m.render() == (
        '# HELP x_total help\n# TYPE x_total counter\nx_total{k="a\\"b"} 3.0\n'
        "# HELP y y\n# TYPE y gauge\ny 1.0\n"
    )


async def test_collect(pg_pool, bus) -> None:
    await bus.heartbeat("market_data", {"ts": time.time(), "public_connects": 3, "ok": True})
    await pg_pool.execute(
        "INSERT INTO positions (symbol, size, unrealized_pnl, raw)"
        " VALUES ('BTCUSD', -5, 12.5, '{}')"
    )
    await pg_pool.execute(
        "INSERT INTO deploy_state (id, head, origin_main, pending) VALUES (1,'a','b','[{}]')"
    )
    app = make_app(pg_pool, bus)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://m") as c:
        r = await c.get("/metrics")
        assert (await c.get("/")).status_code == 404
    text = r.text
    assert r.status_code == 200
    assert 'tradearena_agent_up{agent="market_data"} 1.0' in text
    assert 'tradearena_agent_up{agent="risk"} 0.0' in text
    assert 'tradearena_agent_stat{agent="market_data",key="public_connects"} 3.0' in text
    assert 'tradearena_position_size{symbol="BTCUSD"} -5.0' in text
    assert "tradearena_kill_switch_active 0.0" in text
    assert "tradearena_deploy_pending_commits 1.0" in text
    assert 'tradearena_feed_age_seconds{table="ticks"} 86400.0' in text
    assert "tradearena_exporter_ok 1.0" in text
    assert await collect(pg_pool, bus)


async def test_alert_bridge(bus) -> None:
    from engine.agents.metrics import AlertBridge
    from engine.common.trading.streams import ALERTS

    a = {"state": "firing", "labels": {"alertname": "DiskFull", "severity": "critical"},
         "annotations": {"summary": "disk 91%"}}  # fmt: skip
    current: list[dict] = [a, {"state": "pending", "labels": {"alertname": "Later"}}]

    async def fetch() -> list[dict]:
        return current

    b = AlertBridge(bus, fetch)
    await b.poll()
    await b.poll()  # still firing: no repeat
    current = []
    await b.poll()
    got = [(k, d["title"], d["severity"]) for _, k, d in await bus.read(ALERTS)]
    assert got == [
        ("monitor.firing", "DiskFull firing", "critical"),
        ("monitor.resolved", "DiskFull resolved", "info"),
    ]

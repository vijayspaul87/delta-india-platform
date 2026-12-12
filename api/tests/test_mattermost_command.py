"""/trend slash command: token check, help, report from stored candles, read-only."""

from datetime import UTC, datetime, timedelta

import pytest

from api.app import create_app


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={"mattermost_command_token": "tok123"})


async def candles(pool, symbol: str, tf: str, n: int, step: timedelta) -> None:
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    for i in range(n):
        p = 100 * 1.002**i
        await pool.execute(
            "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
            " VALUES ($1,$2,$3,$4,$5,$6,$7,1,'test')",
            symbol,
            tf,
            t0 + i * step,
            p,
            p * 1.001,
            p * 0.999,
            p,
        )


def form(**kw: str) -> dict:
    return {
        "content": "&".join(f"{k}={v}" for k, v in kw.items()),
        "headers": {"content-type": "application/x-www-form-urlencoded"},
    }


async def test_trend_command(api):
    url = "/integrations/mattermost/command"
    assert (await api.c.post(url, **form(token="wrong", text="btc"))).status_code == 401
    r = await api.c.post(url, **form(token="tok123", text="help"))
    assert r.json()["response_type"] == "ephemeral" and "/trend" in r.json()["text"]
    r = await api.c.post(url, **form(token="tok123", text="btc"))
    assert "Not enough BTCUSD candles" in r.json()["text"]
    await candles(api.pool, "BTCUSD", "1h", 80, timedelta(hours=1))
    await candles(api.pool, "BTCUSD", "4h", 80, timedelta(hours=4))
    r = await api.c.post(url, **form(token="tok123", text=""))
    a = r.json()["attachments"][0]
    assert r.json()["response_type"] == "in_channel" and "BTCUSD trend" in a["title"]
    assert "strong up" in a["title"] and "What to do" in a["text"]
    r = await api.c.post(url, **form(token="tok123", text="doge"))
    assert "Unknown symbol" in r.json()["text"]
    # token in the Authorization header, JSON body, or a GET query string
    r = await api.c.post(url, json={"text": "help"}, headers={"authorization": "Token tok123"})
    assert r.status_code == 200 and "/trend" in r.json()["text"]
    r = await api.c.post(url, json={"token": "tok123", "text": "help"})
    assert r.status_code == 200
    r = await api.c.get(url, params={"token": "tok123", "text": "help"})
    assert r.status_code == 200
    r = await api.c.post(url, json={"text": "help"}, headers={"authorization": "Token nope"})
    assert r.status_code == 401


async def test_disabled_without_token(pg_pool, bus, settings):
    import httpx

    app = create_app(
        settings.model_copy(update={"mattermost_command_token": ""}), pool=pg_pool, bus=bus
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://t"
        ) as c:
            r = await c.post("/integrations/mattermost/command", **form(token="", text="btc"))
            assert r.status_code == 404

"""Market journal in the app: check-ins with answers, outcomes and the scorecard; "Ask now"
(read-only, audited, shared daily limit; off without a key)."""

from datetime import UTC, datetime, timedelta

import pytest

from api.tests.test_reviews_api import Fake
from engine.analysis import marketjournal as mj
from engine.analysis import tradereview as tr
from engine.common import jsonx

CALL = {"headline": "Range between the VAL and VAH", "answers": {k: f"a {k}" for k, _ in
        mj.QUESTIONS}, "bias": "range", "confidence": "low", "target": 50_200.0,
        "invalid": 49_800.0, "horizon_min": "60", "watch": "a break of 50,200"}  # fmt: skip


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={"anthropic_api_key": "test-key", "ai_daily_limit": 2})


async def test_market_journal_feed_and_ask_now(api, monkeypatch):
    await api.create_user()
    await api.login()
    pool = api.pool
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ('BTCUSD','1m',false,$1,50000,50020,49980,50000,'t')",
        [(now - timedelta(minutes=i),) for i in range(1, 200)],
    )
    await pool.execute(
        "INSERT INTO market_checkins (symbol, created_at, price, trend_4h, headline, answers,"
        " bias, confidence, target, invalid, horizon_min, outcome, outcome_note) VALUES"
        " ('BTCUSD', now() - interval '2 hours', 50000, 'up', 'Up from the POC', $1::jsonb,"
        " 'up', 'high', 50300, 49900, 60, 'hit', 'target 50300 reached at 09:12 UTC')",
        jsonx.dumps({"now": "buyers in control"}).decode(),
    )
    d = (await api.c.get("/checkins")).json()
    assert d["on"] and d["every_min"] == 15 and d["symbols"] == ["BTCUSD", "XAUTUSD"]
    assert d["questions"][0]["key"] == "now"
    [it] = d["items"]
    assert it["outcome"] == "hit" and it["answers"][0]["a"] == "buyers in control"
    assert it["answers"][1]["q"].startswith("Where are the important levels")
    assert d["scorecards"]["BTCUSD"]["hit"] == 1 and d["scorecards"]["XAUTUSD"]["calls"] == 0
    # Ask now
    fake = Fake(jsonx.dumps(CALL).decode())
    monkeypatch.setattr(tr, "make_client", lambda s: fake)
    r = await api.req("POST", "/checkins/btcusd")
    assert r.status_code == 200, r.text
    assert r.json()["bias"] == "range" and r.json()["by"] == "user:vijay"
    assert "Scorecard (BTCUSD" in fake.calls[0]["messages"][0]["content"]
    assert (await api.req("POST", "/checkins/ETHUSD")).status_code == 404
    r = await api.req("POST", "/checkins/XAUTUSD")  # no gold candles
    assert r.status_code == 409 and r.json()["detail"]["error"] == "no_data"
    assert (await api.req("POST", "/checkins/BTCUSD")).status_code == 429  # limit of 2
    n = await pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'ai.checkin'")
    assert n == 1
    only = (await api.c.get("/checkins?symbol=XAUTUSD")).json()
    assert only["items"] == []


async def test_ask_now_off_without_a_key(api, settings):
    api.app.state.core.settings = settings.model_copy(update={"anthropic_api_key": ""})
    await api.create_user()
    await api.login()
    assert (await api.c.get("/checkins")).json()["on"] is False
    r = await api.req("POST", "/checkins/BTCUSD")
    assert r.status_code == 503

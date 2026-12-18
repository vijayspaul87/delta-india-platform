"""AI trade reviews in the app: per-trade reviews and questions, the Analysis feed, review /
ask / digest on demand (read-only, audited, shared daily limit)."""

from types import SimpleNamespace

import pytest
from anthropic.types.beta import BetaTextBlock

from engine.analysis import ai
from engine.analysis import tradereview as tr
from engine.common import jsonx

REVIEW = {"grade": "A", "verdict": "Textbook retest with the trend.", "analysis": "- clean",
          "improve": "none: repeat this", "tags": ["with_trend", "followed_plan"]}  # fmt: skip


class Fake:
    def __init__(self, text):
        self.calls, self.text = [], text
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(
            stop_reason="end_turn",
            model=kw["model"],
            content=[BetaTextBlock(type="text", text=self.text, citations=None)],
        )


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={"anthropic_api_key": "test-key", "ai_daily_limit": 4})


async def paper_trade(pool) -> int:
    return int(
        await pool.fetchval(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, filled_at, closed_at, exit_price,"
            " result, pnl_usd) VALUES ('paper','confluence','BTCUSD','buy',10,50000,49500,"
            " 51500,5,'s1',now() - interval '2 hours',now() - interval '2 hours',now(),51500,"
            " 'tp',15) RETURNING id"
        )
    )


async def test_review_ask_feed_and_digest(api, monkeypatch):
    await api.create_user()
    await api.login()
    tid = await paper_trade(api.pool)
    key = f"paper:{tid}"
    fake = Fake(jsonx.dumps(REVIEW).decode())
    monkeypatch.setattr(tr, "make_client", lambda s: fake)
    r = await api.req("POST", f"/reviews/{key}/analyze")
    assert r.status_code == 200, r.text
    assert r.json()["phase"] == "close" and r.json()["grade"] == "A"
    # a question about the trade: plain text, kept on the trade
    fake.text = "It worked because the retest held at 50,000."
    r = await api.req("POST", f"/reviews/{key}/ask", json={"question": "why did it work?"})
    assert r.status_code == 200 and "retest held" in r.json()["answer"]
    assert "format" not in fake.calls[-1]["output_config"]
    got = (await api.c.get(f"/reviews?keys={key},nope")).json()
    assert [x["phase"] for x in got[key]] == ["close", "question"] and got["nope"] == []
    assert got[key][0]["tags"] == ["with_trend", "followed_plan"] and float(got[key][0]["r"]) == 3
    assert got[key][1]["question"] == "why did it work?" and got[key][1]["by"] == "user:vijay"
    # /ask from the app: kept in Journal -> Analysis
    monkeypatch.setattr(ai, "make_client", lambda s: Fake("Bias up; watch 51,000."))
    r = await api.req("POST", "/reviews/ask", json={"question": "market read?"})
    assert r.json()["ok"] and "watch 51,000" in r.json()["answer"]
    feed = (await api.c.get("/reviews/feed")).json()
    assert feed["ai_on"] and feed["tally"]["trades"] == 1 and feed["tally"]["grades"] == {"A": 1}
    assert [x["phase"] for x in feed["recent"]] == ["question", "question", "close"]
    assert feed["recent"][0]["trade_key"] is None
    # the digest on demand, then the shared daily limit (4) is reached
    fake.text = jsonx.dumps(
        {"summary": "1 trade, +3R.", "changes": [], "keep": "Retests."}
    ).decode()
    r = await api.req("POST", "/reviews/digest")
    assert r.status_code == 200 and "Keep: Retests." in r.json()["text"]
    assert (await api.c.get("/reviews/feed")).json()["digests"][0]["trades"] == 1
    r = await api.req("POST", f"/reviews/{key}/analyze")
    assert r.status_code == 429
    actions = [x["action"] for x in await api.pool.fetch("SELECT action FROM audit_log")]
    assert {"ai.review", "ai.ask", "ai.digest"} <= set(actions)


async def test_unknown_trade_and_ai_off(api, settings):
    await api.create_user()
    await api.login()
    assert (await api.req("POST", "/reviews/paper:999/analyze")).status_code == 404
    api.app.state.core.settings = settings.model_copy(update={"anthropic_api_key": ""})
    r = await api.req("POST", "/reviews/ask", json={"question": "hi there"})
    assert r.status_code == 503

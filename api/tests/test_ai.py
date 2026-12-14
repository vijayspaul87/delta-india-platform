"""AI analyst (/ask): what is sent to Claude, failures as text, the Mattermost command."""

from datetime import UTC, datetime
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from anthropic.types.beta import BetaTextBlock

from api.routes import mattermost as mm
from engine.analysis import ai

URL = "/integrations/mattermost"


class FakeClaude:
    """Stands in for anthropic.AsyncAnthropic: records the request, returns a canned reply."""

    def __init__(self, text="**Bias:** up. Watch 47,500.", stop="end_turn", error=None):
        self.calls = []
        self.text, self.stop, self.error = text, stop, error
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return SimpleNamespace(
            stop_reason=self.stop,
            model=kw["model"],
            content=[BetaTextBlock(type="text", text=self.text, citations=None)],
        )


@pytest.fixture
def settings(settings):
    return settings.model_copy(
        update={
            "anthropic_api_key": "test-key",
            "mattermost_command_token": "tok",
            "mattermost_trader": "vijay",
            "mattermost_internal_url": "http://mattermost:8065",
        }
    )


async def seed(pool):
    await pool.execute(
        "INSERT INTO wallet_snapshots (ts, asset, balance, equity, available, raw)"
        " VALUES (now(), 'USD', 3500, 3529, 3400, '{}')"
    )
    await pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, liquidation_price, raw)"
        " VALUES ('BTCUSD', 2, 47900, 47100, '{}')"
    )


async def test_ask_sends_a_data_snapshot_and_no_tools(api, settings):
    await seed(api.pool)
    fake = FakeClaude()
    a = await ai.ask(settings, api.pool, "Should I hold my BTC long?", client=fake,
                     now=datetime.now(UTC))  # fmt: skip
    assert a.ok and "Watch 47,500" in a.text
    (kw,) = fake.calls
    assert kw["model"] == "claude-opus-5-5" and kw["output_config"] == {"effort": "medium"}
    assert kw["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in kw["betas"]
    assert "tools" not in kw and "never say or imply that you did" in kw["system"]
    content = kw["messages"][0]["content"]
    assert content.startswith("<data>") and "</data>" in content
    assert "Symbol: BTCUSD" in content and "Account: equity 3,529.00 USD" in content
    assert "Position BTCUSD: LONG 2 contracts @ 47,900.0" in content
    assert content.endswith("Question: Should I hold my BTC long?")


async def test_eth_questions_get_the_eth_snapshot_and_failures_are_text(api, settings):
    fake = FakeClaude()
    await ai.ask(settings, api.pool, "what about eth today", client=fake)
    assert "Symbol: ETHUSD" in fake.calls[0]["messages"][0]["content"]
    refused = await ai.ask(settings, api.pool, "x", client=FakeClaude(stop="refusal"))
    assert not refused.ok and "declined" in refused.text
    down = FakeClaude(error=anthropic.APIConnectionError(request=httpx.Request("POST", "http://x")))
    r = await ai.ask(settings, api.pool, "x", client=down)
    assert not r.ok and "could not reach" in r.text
    off = await ai.ask(settings.model_copy(update={"anthropic_api_key": ""}), api.pool, "x")
    assert not off.ok and "off" in off.text


def slash(text, command="/ask", **extra):
    body = f"token=tok&command={command}&user_name=vijay&text={text}"
    for k, v in extra.items():
        body += f"&{k}={v}"
    return {"content": body, "headers": {"content-type": "application/x-www-form-urlencoded"}}


async def test_ask_command_answers_in_channel_with_a_daily_cap(api, settings, monkeypatch):
    fake = FakeClaude(text="Range 47,400-47,850.")
    monkeypatch.setattr(ai, "make_client", lambda s: fake)
    r = (await api.c.post(f"{URL}/command", **slash("what now on ETH?"))).json()
    assert r["response_type"] == "in_channel" and "Range 47,400-47,850." in r["text"]
    assert "vijay asked:** what now on ETH?" in r["text"] and "read-only" in r["text"]
    assert "Symbol: ETHUSD" in fake.calls[0]["messages"][0]["content"]
    assert await api.pool.fetchval("SELECT count(*) FROM audit_log WHERE action = 'ai.ask'") == 1
    # an empty /ask gets the default question
    await api.c.post(f"{URL}/command", **slash(""))
    assert fake.calls[1]["messages"][0]["content"].endswith(mm.ASK_DEFAULT)
    # the daily cap
    api.app.state.core.settings = settings.model_copy(update={"ai_daily_limit": 2})
    r = (await api.c.post(f"{URL}/command", **slash("again"))).json()
    assert r["response_type"] == "ephemeral" and "Daily limit of 2" in r["text"]
    assert len(fake.calls) == 2


async def test_delayed_reply_goes_only_to_the_internal_mattermost(api, settings):
    st = SimpleNamespace(settings=settings)
    good = "https://chat.tradearena.co.in/hooks/commands/abc123"
    assert mm._response_url(st, good) == "http://mattermost:8065/hooks/commands/abc123"
    assert mm._response_url(st, "https://evil.example/steal") is None
    assert mm._response_url(st, "https://chat.tradearena.co.in/api/v4/users") is None

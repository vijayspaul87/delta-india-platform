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


async def test_ask_sees_the_recent_idea_alerts_to_explain_them(api, settings):
    """The snapshot carries the last day's idea alerts with their checks and guide row, and
    the system prompt says how to explain them."""
    from engine.common import jsonx

    p = {"entry": 45400, "stop": 45800, "target_2r": 44600, "target_4r": 43800,
         "trend": "down", "why": "7/8 agree at the LH trend line 45,778",
         "checklist": [{"name": "4h trend", "ok": True, "detail": "down"},
                       {"name": "RSI room", "ok": False, "detail": "RSI 30"}],
         "guide": {"means": "the down trend holds", "do": "SELL"}}  # fmt: skip
    await api.pool.execute(
        "INSERT INTO alert_log (severity, kind, title, channels, payload) VALUES"
        " ('important', 'signal.confluence', 'PROBABLE SELL BTCUSD (30m confluence 7/8)',"
        " '{}'::jsonb, $1::jsonb)",
        jsonx.dumps(p).decode(),
    )
    fake = FakeClaude()
    await ai.ask(settings, api.pool, "Why the sell?", client=fake, now=datetime.now(UTC))
    (kw,) = fake.calls
    content = kw["messages"][0]["content"]
    assert "Recent idea alerts (last 24 h" in content
    assert "[confluence] PROBABLE SELL BTCUSD (30m confluence 7/8): entry 45,400.0" in content
    assert "checks: 4h trend yes (down), RSI room no (RSI 30)" in content
    assert "guide: the down trend holds -> SELL" in content
    assert '"confluence" = a 30m checklist' in kw["system"]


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


async def test_ask_answers_are_kept_in_the_journal_and_ask_trade(api, monkeypatch):
    from engine.analysis import tradereview as tr

    fake = FakeClaude(text="Hold: the trend is up.")
    monkeypatch.setattr(ai, "make_client", lambda s: fake)
    await api.c.post(f"{URL}/command", **slash("hold my btc?"))
    row = await api.pool.fetchrow("SELECT * FROM trade_reviews")
    assert row["phase"] == "question" and row["trade_key"] is None
    assert row["question"] == "hold my btc?" and row["analysis"] == "Hold: the trend is up."
    assert row["created_by"] == "mattermost:vijay"
    # /ask trade <key> <question>: about one trade, kept on it
    tid = await api.pool.fetchval(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, opened_at, filled_at) VALUES ('paper','autopilot',"
        " 'BTCUSD','buy',10,50000,49500,51500,5,'a1',now(),now()) RETURNING id"
    )
    tfake = FakeClaude(text="The stop sits under the zone: fine.")
    monkeypatch.setattr(tr, "make_client", lambda s: tfake)
    r = (await api.c.post(f"{URL}/command", **slash(f"trade paper:{tid} is the stop ok?"))).json()
    assert "stop sits under the zone" in r["text"] and "Saved to the journal" in r["text"]
    assert "Trade paper:" in tfake.calls[0]["messages"][0]["content"]
    keys = [x["trade_key"] for x in await api.pool.fetch("SELECT trade_key FROM trade_reviews")]
    assert f"paper:{tid}" in keys
    r = (await api.c.post(f"{URL}/command", **slash("trade paper:999 why"))).json()
    assert "No trade `paper:999`" in r["text"]


async def test_delayed_reply_goes_only_to_the_internal_mattermost(api, settings):
    st = SimpleNamespace(settings=settings)
    good = "https://chat.tradearena.co.in/hooks/commands/abc123"
    assert mm._response_url(st, good) == "http://mattermost:8065/hooks/commands/abc123"
    assert mm._response_url(st, "https://evil.example/steal") is None
    assert mm._response_url(st, "https://chat.tradearena.co.in/api/v4/users") is None


async def seed_paper(pool):
    for i, (pnl, res) in enumerate([("20", "tp"), ("-10", "sl"), ("30", "tp")]):
        await pool.execute(
            "INSERT INTO bot_trades (mode, symbol, side, size, entry, stop_loss, take_profit,"
            " risk_usd, setup_id, opened_at, closed_at, exit_price, result, pnl_usd, strategy)"
            " VALUES ('paper','BTCUSD','buy',100,47000,46900,47300,10,$1,"
            " now() - make_interval(hours => $2), now() - make_interval(hours => $2 - 1),"
            " 47100,$3,$4,'ob_zones_7m')",
            f"s{i}", 10 - i, res, pnl,
        )  # fmt: skip
    await pool.execute(
        "INSERT INTO backtests (id, user_id, strategy, request, params, status, summary,"
        " finished_at) VALUES (gen_random_uuid(), (SELECT min(id) FROM users), 'ob_zones_7m',"
        " '{\"symbol\": \"BTCUSD\", \"days\": 180}', '{}', 'done',"
        ' \'{"all": {"trades": 45, "win_rate": 40, "avg_r": 0.82, "profit_factor": 2.14,'
        ' "return_pct": 9, "max_dd_pct": 3}}\', now())'
    )


async def test_bot_analysis_api_and_ask_paper(api, settings, monkeypatch):
    await api.create_user()
    await api.login()
    await seed_paper(api.pool)
    r = await api.req("GET", "/bot/analysis?mode=paper&days=30")
    assert r.status_code == 200
    a = r.json()
    [s] = a["strategies"]
    assert s["strategy"] == "ob_zones_7m" and s["trades"] == 3 and s["avg_r"] == 1.333
    assert s["backtest"]["avg_r"] == 0.82 and s["backtest"]["days"] == 180
    assert s["verdict"] == "wait" and len(s["curve"]) == 3
    assert (await api.req("GET", "/bot/analysis?mode=live&days=0")).json()["strategies"] == []
    assert (await api.req("GET", "/bot/analysis?mode=x")).status_code == 422

    fake = FakeClaude(text="ob_zones_7m: too early.")
    monkeypatch.setattr(ai, "make_client", lambda s: fake)
    await api.c.post(f"{URL}/command", **slash("paper"))
    content = fake.calls[0]["messages"][0]["content"]
    assert content.endswith(mm.ASK_PAPER)
    assert "Bot paper results (last 30 days)" in content
    assert "Bot paper results (all time)" in content
    assert "ob_zones_7m: 3 trades" in content and "backtest +0.82R/trade" in content
    assert "judge each strategy on R per trade" in fake.calls[0]["system"]

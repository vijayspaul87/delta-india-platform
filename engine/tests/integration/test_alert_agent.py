"""Alert agent: severity routing, dedupe, alert_log, account events, agent-down, Healthchecks."""

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import httpx

from engine.agents.alerts.agent import AlertAgent
from engine.agents.alerts.channels import Alert, Healthchecks, Mattermost, Ntfy, WebPush
from engine.common import jsonx
from engine.common.config import Settings


class Rec:
    def __init__(self, result="sent"):
        self.got: list[Alert] = []
        self.result = result

    async def send(self, a):
        self.got.append(a)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class HC:
    def __init__(self):
        self.pings: list[bool] = []

    async def ping(self, ok, body=""):
        self.pings.append(ok)
        return "sent"


def make(pool, bus, **kw):
    ch = {"mattermost": Rec(), "webpush": Rec(), "ntfy": Rec(), "healthchecks": HC()}
    agent = AlertAgent(pool, bus, **ch, **kw)
    return agent, ch


async def test_routing_by_severity_and_alert_log(pg_pool, bus):
    agent, ch = make(pg_pool, bus)
    await agent.handle(
        "acct.fills",
        "fill",
        {"fill_id": "1", "symbol": "BTCUSD", "side": "buy", "size": "1", "price": "50000"},
    )
    await agent.handle(
        "trade.outcomes",
        "intent",
        {"intent_id": "x", "status": "rejected", "reason": "max_order_size"},
    )
    await agent.handle("alerts", "kill.manual", {"severity": "critical", "by": "user:vijay"})
    assert [a.kind for a in ch["mattermost"].got] == ["fill", "risk.rejected", "kill.manual"]
    assert [a.kind for a in ch["webpush"].got] == ["risk.rejected", "kill.manual"]
    assert [a.kind for a in ch["ntfy"].got] == ["risk.rejected", "kill.manual"]
    assert ch["ntfy"].got[-1].title == "KILL SWITCH activated by user:vijay"
    rows = await pg_pool.fetch("SELECT severity, kind, channels FROM alert_log ORDER BY id")
    assert [(r["severity"], r["kind"]) for r in rows] == [
        ("info", "fill"),
        ("important", "risk.rejected"),
        ("critical", "kill.manual"),
    ]
    assert jsonx.loads(rows[2]["channels"]) == {
        "mattermost": "sent",
        "webpush": "sent",
        "ntfy": "sent",
    }


async def test_channel_failure_is_isolated_and_logged(pg_pool, bus):
    agent, ch = make(pg_pool, bus)
    ch["mattermost"].result = RuntimeError("boom")
    await agent.handle("alerts", "recon.mismatch", {"agent": "reconciliation"})
    assert len(ch["ntfy"].got) == 1
    chans = jsonx.loads(await pg_pool.fetchval("SELECT channels FROM alert_log"))
    assert chans["mattermost"] == "error: RuntimeError" and chans["ntfy"] == "sent"


async def test_dedupe(pg_pool, bus):
    agent, ch = make(pg_pool, bus, dedupe_s=60)
    for _ in range(3):
        await agent.handle("alerts", "recon.mismatch", {"agent": "reconciliation"})
    await agent.handle("alerts", "kill.auto", {"agent": "reconciliation"})
    assert [a.kind for a in ch["ntfy"].got] == ["recon.mismatch", "kill.auto"]
    assert agent.stats["suppressed"] == 2


async def test_dedupe_keeps_two_trades_on_one_symbol(pg_pool, bus):
    agent, ch = make(pg_pool, bus, dedupe_s=60)
    for who in ("bot:1", "bot:2", "bot:1"):
        await agent.handle("alerts", "bot.open", {"agent": who, "symbol": "BTCUSD"})
    assert len(ch["ntfy"].got) + len(ch["mattermost"].got) >= 2
    assert agent.stats["suppressed"] == 1


async def test_deadman_failure_alerts_once_per_window(pg_pool, bus):
    agent, ch = make(pg_pool, bus, dedupe_s=0)  # even with dedupe off, this kind is throttled
    for _ in range(5):
        await agent.handle("alerts", "deadman.register_failed",
                           {"agent": "execution", "error": "Signature Mismatch"})  # fmt: skip
    assert [a.kind for a in ch["ntfy"].got] == ["deadman.register_failed"]
    assert agent.stats["suppressed"] == 4


async def test_positions_open_close_and_liquidation_risk(pg_pool, bus):
    agent, ch = make(pg_pool, bus)
    await pg_pool.execute(
        "INSERT INTO mark_prices (ts, symbol, price) VALUES ($1,'BTCUSD',$2)",
        datetime.now(UTC),
        Decimal("50000"),
    )
    await agent.handle(
        "acct.positions",
        "position_update",
        {"symbol": "BTCUSD", "size": "5", "entry_price": "50000", "liquidation_price": "48000"},
    )  # 4% away < 5% limit
    await agent.handle(
        "acct.positions",
        "position_update",
        {"symbol": "BTCUSD", "size": "0", "liquidation_price": None},
    )
    kinds = [a.kind for a in ch["mattermost"].got]
    assert kinds == ["position.opened", "liquidation.risk", "position.closed"]
    assert [a.kind for a in ch["ntfy"].got] == kinds  # important + critical both reach ntfy


async def test_forced_liquidation_fill_is_critical(pg_pool, bus):
    agent, ch = make(pg_pool, bus)
    await agent.handle(
        "acct.fills",
        "fill",
        {
            "fill_id": "9",
            "symbol": "BTCUSD",
            "side": "sell",
            "size": "5",
            "price": "1",
            "reason": "liquidation",
        },
    )
    assert ch["ntfy"].got[0].title.startswith("FORCED LIQUIDATION")


async def test_agent_down_and_recovered_and_healthchecks(pg_pool, bus):
    agent, ch = make(pg_pool, bus, agent_down_s=0.2)
    await agent.check_agents()  # nothing ever seen: no alert
    await bus.heartbeat("risk", {"ok": True}, ttl_s=1)
    await agent.check_agents()
    await agent.ping_healthchecks()
    await bus.redis.delete(bus._s("health:risk"))
    await asyncio.sleep(0.25)
    await agent.check_agents()
    await agent.check_agents()  # still down: alerted once
    await agent.ping_healthchecks()
    await bus.heartbeat("risk", {"ok": True}, ttl_s=1)
    await agent.check_agents()
    assert [a.kind for a in ch["mattermost"].got] == ["agent.down", "agent.recovered"]
    assert [a.kind for a in ch["ntfy"].got] == ["agent.down", "agent.recovered"]
    assert ch["healthchecks"].pings == [True, False]


async def test_consumes_bus_end_to_end(pg_pool, bus):
    agent, ch = make(pg_pool, bus, health_interval_s=0.1)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.2)
    await bus.publish_json("alerts", "auth.new_device", {"severity": "critical", "user": "v"})
    for _ in range(50):
        if agent.stats["sent"]:
            break
        await asyncio.sleep(0.05)
    agent.stop()
    await task
    assert ch["ntfy"].got[0].title == "New device login: v"
    assert agent.stats["sent"] == 1 and (await bus.health("alerts"))["agent"] == "alerts"


# ------------------------------------------------------------------ real channel adapters


def mock_http(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_mattermost_ntfy_healthchecks_requests():
    seen: list[httpx.Request] = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, json={"ok": True})

    s = Settings(
        mattermost_webhook_url="https://chat.example/hooks/abc",
        ntfy_topic="delta-topic",
        ntfy_token="tk_x",
        healthchecks_url="https://hc-ping.com/uuid",
    )
    a = Alert("critical", "kill.manual", "KILL", "body", {})
    async with mock_http(handler) as http:
        assert await Mattermost(s, http).send(a) == "sent"
        assert await Ntfy(s, http).send(a) == "sent"
        assert await Healthchecks(s, http).ping(False, "down: risk") == "sent"
    tg, po, hc = seen
    assert str(tg.url) == "https://chat.example/hooks/abc"
    (att,) = jsonx.loads(tg.content)["attachments"]
    assert att["color"] == "#D93F3F" and att["title"] == ":octagonal_sign: **CRITICAL** · KILL"
    assert att["text"] == "body" and "KILL" in att["fallback"]
    assert str(po.url) == "https://ntfy.sh" and po.headers["authorization"] == "Bearer tk_x"
    msg = jsonx.loads(po.content)
    assert msg["topic"] == "delta-topic" and msg["priority"] == 5 and msg["title"] == "KILL"
    assert str(hc.url) == "https://hc-ping.com/uuid/fail"


async def test_channel_errors_never_leak_token_and_unconfigured_skips(pg_pool):
    s = Settings(mattermost_webhook_url="https://chat.example/hooks/SECRET")
    a = Alert("info", "fill", "t", "b", {})
    async with mock_http(lambda r: httpx.Response(401)) as http:
        res = await Mattermost(s, http).send(a)
        assert res == "error: HTTP 401" and "SECRET" not in res
        assert (await Ntfy(Settings(), http).send(a)).startswith("skipped")
        r = await Ntfy(Settings(ntfy_topic="t"), http).send(a)
        assert r == "error: HTTP 401"
        assert (await Healthchecks(Settings(), http).ping(True)).startswith("skipped")
    assert (await WebPush(Settings(), pg_pool).send(a)).startswith("skipped")


async def test_webpush_sends_and_prunes_gone_subscriptions(pg_pool, monkeypatch):
    from api.admin import vapid_keys

    priv, pub = vapid_keys()
    s = Settings(vapid_private_key=priv, vapid_public_key=pub)
    uid = await pg_pool.fetchval(
        "INSERT INTO users (username, totp_secret) VALUES ('u', 'x') RETURNING id"
    )
    for ep in ("https://push.example/ok", "https://push.example/gone"):
        await pg_pool.execute(
            "INSERT INTO push_subscriptions (endpoint, user_id, keys)"
            ' VALUES ($1, $2, \'{"p256dh": "a", "auth": "b"}\')',
            ep,
            uid,
        )
    calls = []

    class Gone(Exception):
        response = httpx.Response(410)

    def fake_push(self, info, payload, severity):
        calls.append((info["endpoint"], jsonx.loads(payload)["title"]))
        if info["endpoint"].endswith("gone"):
            raise Gone()

    monkeypatch.setattr(WebPush, "_push", fake_push)
    res = await WebPush(s, pg_pool).send(Alert("important", "k", "T", "b", {}))
    assert res == "sent 1/2; error: gone"
    assert sorted(calls) == [("https://push.example/gone", "T"), ("https://push.example/ok", "T")]
    assert await pg_pool.fetchval("SELECT count(*) FROM push_subscriptions") == 1


async def test_daily_summary_once_a_day_with_the_numbers(pg_pool, bus):
    from datetime import timedelta

    from engine.common.trading.state import add_wallet_snapshot

    pool = pg_pool
    now = datetime.now(UTC).replace(microsecond=0)
    await pool.execute(
        "INSERT INTO wallet_snapshots (ts, asset, balance, equity, raw)"
        " VALUES ($1, 'USD', 10000, 10000, '{}')",
        now - timedelta(hours=25),
    )
    await add_wallet_snapshot(pool, [{"asset_symbol": "USD", "balance": "10250"}])
    for i, origin in enumerate(["manual", "webhook:tv-btc", "webhook:tv-btc", "strategy:ob_bands"]):
        await pool.execute(
            "INSERT INTO fills (fill_id, origin, symbol, side, size, price, ts)"
            " VALUES ($1, $2, 'BTCUSD', 'buy', 1, 50000, $3)",
            f"f{i}", origin, now - timedelta(hours=1),
        )  # fmt: skip
    await pool.execute(
        "INSERT INTO positions (symbol, product_id, size, raw) VALUES ('BTCUSD', 84, 2, '{}')"
    )
    due = (now - timedelta(minutes=1)).strftime("%H:%M")
    agent, ch = make(pool, bus, daily_summary_utc=due, clock=lambda: now)
    await agent.daily_summary()
    (a,) = ch["ntfy"].got  # important: phone push + ntfy + Mattermost
    assert a.kind == "summary.daily" and a.title == "Daily summary: +250.00 USD"
    assert "Equity 10,250.00 USD, +250.00 (+2.50%) in 24h" in a.body
    assert "Fills: 4 (TradingView 2, manual 1, ob_bands 1)" in a.body
    assert "Open positions: BTCUSD +2" in a.body
    # sent once: the next minute (or a restart) does not send it again
    await agent.daily_summary()
    agent2, ch2 = make(pool, bus, daily_summary_utc=due, clock=lambda: now)
    await agent2.daily_summary()
    assert len(ch["ntfy"].got) == 1 and ch2["ntfy"].got == []
    # not before its time, and off when unset
    later = (now + timedelta(minutes=5)).strftime("%H:%M")
    agent3, ch3 = make(pool, bus, daily_summary_utc=later, clock=lambda: now)
    await agent3.daily_summary()
    agent4, ch4 = make(pool, bus, daily_summary_utc="", clock=lambda: now)
    await agent4.daily_summary()
    assert ch3["ntfy"].got == [] and ch4["ntfy"].got == []


async def test_server_renewal_reminders_once_per_step(pg_pool, bus):
    from datetime import date

    agent, ch = make(pg_pool, bus)
    await pg_pool.execute("UPDATE server_info SET renewal_date = '2026-12-20'")
    await agent.server_check(today=date(2026, 12, 1))  # 19 days: the 30-day step
    await agent.server_check(today=date(2026, 12, 2))  # same step: nothing new
    await agent.server_check(today=date(2026, 12, 14))  # 6 days: the 7-day step, critical
    got = [a for a in ch["mattermost"].got if a.kind == "server.renewal"]
    assert [a.severity for a in got] == ["important", "critical"]
    assert "due in 6 days" in got[1].title


async def test_weekly_report_numbers_and_schedule(pg_pool, bus):
    from datetime import timedelta

    pool = pg_pool
    now = datetime.now(UTC).replace(microsecond=0)
    day = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"][now.weekday()]
    due = (now - timedelta(minutes=1)).strftime("%H:%M")  # today's report is just due
    await pool.execute(
        "INSERT INTO wallet_snapshots (ts, asset, balance, equity, raw) VALUES"
        " ($1, 'USD', 10000, 10000, '{}'), ($2, 'USD', 10070, 10070, '{}')",
        now - timedelta(days=8),
        now - timedelta(minutes=5),
    )
    fills = [  # (symbol, side, size, price, days ago)
        ("BTCUSD", "buy", 1, 50000, 10),  # last week: long -50
        ("BTCUSD", "sell", 1, 49950, 9),
        ("BTCUSD", "buy", 1, 50000, 5),  # this week: long +100
        ("BTCUSD", "sell", 1, 50100, 4),
        ("BTCUSD", "sell", 1, 50200, 3),  # short -50
        ("BTCUSD", "buy", 1, 50250, 2),
        ("ETHUSD", "buy", 2, 3000, 2),  # long +20
        ("ETHUSD", "sell", 2, 3010, 1),
    ]
    for i, (sym, side, size, px, ago) in enumerate(fills):
        await pool.execute(
            "INSERT INTO fills (fill_id, origin, symbol, side, size, price, ts)"
            " VALUES ($1, 'manual', $2, $3, $4, $5, $6)",
            f"w{i}", sym, side, size, px, now - timedelta(days=ago),
        )  # fmt: skip
    bot = [  # (mode, strategy, entry_kind, result, pnl)
        ("paper", "pullback", "market", "tp", "9.6"),
        ("paper", "pullback", "limit", "sl", "-5"),
        ("paper", "pullback", "limit", "cancelled", None),
        ("paper", "ob_bands", "market", "tp", "10"),
        ("live", "pullback", "market", "tp", "4"),
    ]
    for i, (mode, strat, kind, res, pnl) in enumerate(bot):
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, entry_kind, opened_at, closed_at, result, pnl_usd)"
            " VALUES ($1,$2,'BTCUSD','buy',10,50000,49700,50600,5,$3,$4,$5,$5,$6,$7)",
            mode, strat, f"b{i}", kind, now - timedelta(days=1, hours=i), res,
            None if pnl is None else Decimal(pnl),
        )  # fmt: skip
    await pool.execute(
        "INSERT INTO alert_log (severity, kind, title, body, channels) VALUES"
        " ('critical', 'kill.manual', 'KILL', '', '{}'::jsonb)"
    )

    agent, ch = make(pool, bus, daily_summary_utc=due, weekly_report_day=day,
                     clock=lambda: now)  # fmt: skip
    await agent.weekly_report()
    (a,) = ch["mattermost"].got
    assert a.kind == "summary.weekly" and a.title == "Weekly report: +$70.00"
    b = a.body
    assert "Equity 10,070.00 USD, +$70.00 (+0.70%) this week" in b
    assert "Your trades: 3 closed, 2 won (67%), net +$70.00 (last week -$50.00)" in b
    assert "Average win +$60.00 · average loss -$50.00 · profit factor 2.40" in b
    assert "Best BTCUSD +$100.00 · worst BTCUSD -$50.00" in b
    assert "Per symbol: BTCUSD +$50.00, ETHUSD +$20.00" in b
    assert "Long vs short: long +$120.00, short -$50.00" in b
    assert "Bot PAPER: 3 trades, 2 won (67%), net +$1,460.00, average +0.97R" in b
    assert "per strategy: ob_bands 1 / +$1,000.00, pullback 2 / +$460.00" in b
    assert "market entries 2 / +$1,960.00, limit entries 1 / -$500.00 (1 not filled)" in b
    assert "Bot LIVE: 1 trades, 1 won (100%), net +$4.00, average +0.80R" in b
    assert "Orders refused by Risk: 0 · kill switch used: 1" in b
    # with the owner's USD -> INR rate: rupees next to the dollars
    await pool.execute("UPDATE display_settings SET usd_inr = 85")
    await pool.execute("DELETE FROM alert_log WHERE kind = 'summary.weekly'")
    agent5, ch5 = make(pool, bus, daily_summary_utc=due, weekly_report_day=day,
                       clock=lambda: now)  # fmt: skip
    await agent5.weekly_report()
    (r,) = ch5["mattermost"].got
    assert "Equity 10,070.00 USD (≈ ₹8,55,950), +$70.00 (+0.70%) (≈ +₹5,950) this week" in r.body
    assert "net +$70.00 (≈ +₹5,950) (last week -$50.00)" in r.body
    assert r.payload["usd_inr"] == "85"
    await pool.execute("UPDATE display_settings SET usd_inr = NULL")
    # once a week: a restart does not send it again
    await agent.weekly_report()
    agent2, ch2 = make(pool, bus, daily_summary_utc=due, weekly_report_day=day,
                       clock=lambda: now)  # fmt: skip
    await agent2.weekly_report()
    assert len(ch["mattermost"].got) == 1 and ch2["mattermost"].got == []
    # not before its time on the day, and off when the day is unset
    await pool.execute("DELETE FROM alert_log WHERE kind = 'summary.weekly'")
    later = (now + timedelta(minutes=5)).strftime("%H:%M")
    agent3, ch3 = make(pool, bus, daily_summary_utc=later, weekly_report_day=day,
                       clock=lambda: now)  # fmt: skip
    await agent3.weekly_report()
    agent4, ch4 = make(pool, bus, daily_summary_utc=due, weekly_report_day="",
                       clock=lambda: now)  # fmt: skip
    await agent4.weekly_report()
    assert ch3["mattermost"].got == [] and ch4["mattermost"].got == []


async def test_bot_report_table_winner_and_schedule(pg_pool, bus):
    from engine.common.mmformat import alert_message

    pool = pg_pool
    now = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)  # a Tuesday, the 1st: all three are due
    trades = [  # (mode, strategy, pnl, hours before the report) ; risk 5 -> R = pnl / 5
        ("paper", "ob_zones_7m", "15", 2), ("paper", "ob_zones_7m", "-5", 3),
        ("paper", "pullback", "-5", 4), ("live", "pullback", "5", 5),
        ("paper", "mtf_trend", "20", 24 * 3), ("paper", "pullback", "10", 24 * 20),
    ]  # fmt: skip
    for i, (mode, strat, pnl, h) in enumerate(trades):
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd)"
            " VALUES ($1,$2,'BTCUSD','buy',10,50000,49700,50600,5,$3,$4,$4,'tp',$5)",
            mode, strat, f"r{i}", now - timedelta(hours=h), Decimal(pnl),
        )  # fmt: skip
    agent, ch = make(pool, bus, daily_summary_utc="09:30", weekly_report_day="tue",
                     clock=lambda: now)  # fmt: skip
    await agent.bot_reports()
    got = {a.payload["period"]: a for a in ch["mattermost"].got}
    assert set(got) == {"day", "week", "month"}
    day = got["day"]
    assert day.kind == "bot.report" and day.title.startswith("Daily auto-trading report")
    assert [(r["strategy"], r["mode"], r["total_r"]) for r in day.payload["rows"]] == [
        ("ob_zones_7m", "paper", 2.0), ("pullback", "live", 1.0),
        ("pullback", "paper", -1.0),
    ]  # fmt: skip
    assert "Winner: **ob_zones_7m** (paper) +2.00R over 2 trades" in day.payload["winner"]
    assert (
        "| :trophy: | ob_zones_7m | PAPER | 2 | 50.0% | +1.00R | **+2.00R** | +$1,000.00 |"
        in (day.payload["table"])
    )
    assert "LIVE 1 trades +1.00R +$5.00" in day.payload["totals"]
    assert got["week"].payload["rows"][0]["strategy"] == "mtf_trend"  # +4R this week
    assert got["month"].payload["label"] == "November 2026" and got["month"].payload["trades"] == 2
    text = alert_message("important", "bot.report", day.title, day.body, day.payload)
    assert "Winner" in text["attachments"][0]["text"]
    # each once: a restart does not repeat them
    agent2, ch2 = make(pool, bus, daily_summary_utc="09:30", weekly_report_day="tue",
                       clock=lambda: now)  # fmt: skip
    await agent2.bot_reports()
    assert ch2["mattermost"].got == []


async def test_price_alert_fires_once_when_mark_crosses(pg_pool, bus):
    agent, ch = make(pg_pool, bus)

    async def mark(p):
        await pg_pool.execute(
            "INSERT INTO mark_prices (ts, symbol, price) VALUES (now(), 'BTCUSD', $1)"
            " ON CONFLICT DO NOTHING",
            Decimal(p),
        )
        await asyncio.sleep(0.002)  # a later ts for the next mark

    up = await pg_pool.fetchval(
        "INSERT INTO price_alerts (symbol, price, note, created_by)"
        " VALUES ('BTCUSD', 46000, 'breakout', 'user:t') RETURNING id"
    )
    await pg_pool.execute(
        "INSERT INTO price_alerts (symbol, price, created_by) VALUES ('BTCUSD', 44000, 'user:t')"
    )
    await mark("45500")
    await agent.price_alerts()  # first look: remembers the mark, fires nothing
    assert ch["mattermost"].got == []
    await mark("45900")
    await agent.price_alerts()
    assert ch["mattermost"].got == []
    await mark("46050")
    await agent.price_alerts()  # crossed 46000 up
    (a,) = ch["mattermost"].got
    assert a.kind == "price_alert" and a.severity == "important"
    assert "BTCUSD" in a.title and "46000" in a.title and "breakout" in a.body
    assert [x.kind for x in ch["webpush"].got] == ["price_alert"]
    row = await pg_pool.fetchrow(
        "SELECT active, triggered_price FROM price_alerts WHERE id = $1", up
    )
    assert row["active"] is False and row["triggered_price"] == Decimal("46050")
    await mark("45000")
    await mark("46100")
    await agent.price_alerts()  # one-shot: no second notification; 44000 not crossed
    assert len(ch["mattermost"].got) == 1


async def test_lock_screen_pnl_updates_quietly_and_says_flat_once(pg_pool, monkeypatch):
    """Only phones that chose it; 'sign' never shows an amount; one at once after choosing; then
    every 5 min while a position is open, also with the same text; one "Flat" when the last position
    closes, then quiet; a failure is kept for the Settings page and tried again."""
    from api.admin import vapid_keys
    from engine.agents.alerts.pnlticker import Ticker

    a, b, off = "https://p.example/a", "https://p.example/b", "https://p.example/c"
    uid = await pg_pool.fetchval(
        "INSERT INTO users (username, totp_secret) VALUES ('u', 'x') RETURNING id"
    )
    for ep, mode in ((a, "sign"), (b, "amounts"), (off, "off")):
        await pg_pool.execute(
            "INSERT INTO push_subscriptions (endpoint, user_id, keys, pnl_ticker)"
            ' VALUES ($1, $2, \'{"p256dh": "a", "auth": "b"}\', $3)',
            ep, uid, mode,
        )  # fmt: skip
    t = [0.0]
    ticker = Ticker(every_s=300, clock=lambda: t[0])
    sent, fail, loud = [], [], [True]  # asked for just now: with sound

    def fake_push(self, info, payload, severity, ttl=3600):
        p = jsonx.loads(payload)
        assert p["type"] == "pnl" and p["loud"] is loud[0] and severity == "pnl" and ttl == 120
        if fail:
            raise TimeoutError
        sent.append((info["endpoint"], p["title"], p["body"]))

    monkeypatch.setattr(WebPush, "_push", fake_push)
    priv, pub = vapid_keys()
    push = WebPush(Settings(vapid_private_key=priv, vapid_public_key=pub), pg_pool)

    async def tick():
        return await ticker.tick(pg_pool, push.send_pnl)

    assert await tick() == 2  # just chosen: one at once, flat or not
    assert {x[1] for x in sent} == {"Flat: no open positions"}
    loud[0] = False
    assert await tick() == 0
    assert await Ticker().tick(pg_pool, push.send_pnl) == 0  # nor after a restart
    await pg_pool.execute(
        "INSERT INTO positions (symbol, size, unrealized_pnl, raw) VALUES"
        " ('BTCUSD', 2, 12.4, '{}'), ('XAUTUSD', -1, -3.1, '{}')"
    )
    t[0], sent[:] = 301, []
    assert await tick() == 2
    by = {ep: (ti, bo) for ep, ti, bo in sent}
    assert by[b] == ("🟢 BTC +$12.40 · 🔴 Gold \u2212$3.10", "Total +$9.30 after fees")
    assert by[a] == ("🟢 BTC · 🔴 Gold", "After fees")
    await pg_pool.execute("UPDATE positions SET unrealized_pnl = 20 WHERE symbol = 'BTCUSD'")
    t[0] = 400
    assert await tick() == 0  # changed, but under 5 min
    t[0] = 700
    fail.append(1)
    assert await tick() == 2  # 'sign' reads the same: sent again
    q = "SELECT pnl_error FROM push_subscriptions WHERE endpoint = $1"
    assert await pg_pool.fetchval(q, b) == "TimeoutError"
    fail.clear()
    await pg_pool.execute("UPDATE positions SET unrealized_pnl = 21 WHERE symbol = 'BTCUSD'")
    t[0] = 1001
    assert await tick() == 2 and await pg_pool.fetchval(q, b) is None
    await pg_pool.execute("UPDATE positions SET size = 0")
    assert await tick() == 2
    assert sent[-1][1] == "Flat: no open positions"
    assert await tick() == 0
    assert await pg_pool.fetchval("SELECT pnl_sent_at FROM push_subscriptions WHERE endpoint=$1",
                                  off) is None  # fmt: skip


def test_a_locked_phone_gets_the_pnl_at_high_urgency(monkeypatch):
    import pywebpush

    got = {}
    monkeypatch.setattr(pywebpush, "webpush", lambda **k: got.update(k))
    WebPush(Settings(), None)._push({}, "{}", "pnl", 300)  # type: ignore[arg-type]
    assert got["headers"] == {"Urgency": "high"} and got["ttl"] == 300


async def test_strong_only_keeps_weaker_ideas_in_the_app(pg_pool, bus):
    """The owner's phone and Mattermost: STRONG buys and sells, their results, and every safety
    alert. The rest is logged in the app; switched off, everything goes out again."""
    from engine.common import alertroute

    agent, ch = make(pg_pool, bus)

    async def send(kind, **d):
        n = len(ch["mattermost"].got)
        await agent.handle("alerts", kind, {"severity": "important", "symbol": "BTCUSD", **d})
        return len(ch["mattermost"].got) > n

    idea = {"side": "buy", "entry": 48862.5, "stop": 47900}
    assert await send("signal.strong", id="s1", agent="1", verdict={"call": "BUY"}, **idea)
    assert await send("signal.calm", id="c1", agent="2", verdict={"call": "BUY"}, **idea)
    assert [a.kind for a in ch["webpush"].got] == ["signal.strong", "signal.calm"]
    assert not await send("signal.strong", id="s2", agent="3", verdict={"call": "WAIT"}, **idea)
    for i, kind in enumerate(("signal.confluence", "signal.claude", "signal.ob", "signal.zone")):
        assert not await send(kind, id=f"x{i}", agent=kind, verdict={"call": "BUY"}, **idea)
    assert not await send("setup", agent="setup:1", title="READY long BTCUSD",
                          setup={"symbol": "BTCUSD", "side": "buy", "status": "ready"})  # fmt: skip
    # PROBABLE: the best confluence ideas, unless they say WAIT
    sell = {**idea, "side": "sell", "strong": True}
    assert await send("signal.confluence", id="p1", agent="p1", verdict={"call": "SELL"}, **sell)
    assert ch["webpush"].got[-1].title.startswith("🔴 PROBABLE SELL BTC")
    assert not await send("signal.confluence", id="p2", agent="p2", verdict={"call": "WAIT"},
                          **sell)  # fmt: skip
    assert await send("signal.result", id="result:signal.confluence:p1", agent="r5", title="x")
    assert not await send("signal.result", id="result:signal.confluence:p2", agent="r6", title="x")
    # a result goes where its own alert went
    assert await send("signal.result", id="result:signal.strong:s1", agent="r1", title="passed")
    assert not await send("signal.result", id="result:signal.strong:s2", agent="r2", title="x")
    assert not await send("signal.result", id="result:signal.strong:gone", agent="r3", title="x")
    assert not await send("signal.result", id="result:signal.ob:x2", agent="r4", title="x")
    # never held: safety, trades, prices, news
    for kind in ("kill.auto", "bot.close", "price_alert", "econ.event", "btc.move", "feed.down"):
        assert await send(kind, agent=kind, title="t"), kind
    b = await alertroute.board(pg_pool)
    assert b["strong_only"] and {k["kind"]: k["n"] for k in b["kept"]} == {
        "signal.strong": 1, "signal.confluence": 2, "signal.claude": 1, "signal.ob": 1,
        "signal.zone": 1, "setup": 1}  # fmt: skip
    assert "BTC" in b["last_sent"]["title"] and "ON" in alertroute.text(b)
    row = await pg_pool.fetchval("SELECT channels FROM alert_log WHERE kind = 'setup'")
    assert jsonx.loads(row) == alertroute.KEPT
    # a weaker idea that stayed in the app never silences a PROBABLE one; one that was sent does
    from engine.agents.setups import SetupsAgent

    setups = SetupsAgent(pg_pool, bus, ["ETHUSD"], "http://x")
    eth = {
        "severity": "important",
        "symbol": "ETHUSD",
        "side": "buy",
        "entry": 3000.0,
        "stop": 2990,
    }
    await agent.handle("alerts", "signal.ob", {**eth, "id": "e1", "agent": "e1"})
    assert await setups._said_lately("ETHUSD", "buy", 3001)
    assert not await setups._said_lately("ETHUSD", "buy", 3001, sent=True)
    await agent.handle("alerts", "signal.confluence", {**eth, "id": "e2", "agent": "e2",
                                                      "strong": True})  # fmt: skip
    assert await setups._said_lately("ETHUSD", "buy", 3001, sent=True)
    # a database problem never swallows an alert
    pool, agent.pool = agent.pool, None
    assert await agent._kept("signal.ob", {}) is False
    agent.pool = pool
    assert await alertroute.switch(pg_pool, False, "user:x")
    assert not await alertroute.switch(pg_pool, False, "user:x")
    assert await send("signal.ob", id="y", agent="late", verdict={"call": "BUY"}, **idea)


async def test_jarvis_strong_only(pg_pool, bus):
    """Jarvis sees it, may switch it on (undo), and only asks to switch it off."""
    from engine.common import alertroute
    from engine.jarvis import changes
    from engine.jarvis import tools as T

    c = T.Ctx(pool=pg_pool, bus=bus)
    why = {"reason": "the weaker ideas keep losing"}
    assert "ON" in (await T.run_tool(c, "phone_alerts", {}))[1]
    assert "sent already" in (await T.run_tool(c, "strong_alerts_only", why))[1]
    ask = {"kind": "all_alerts", "why": "the owner wants every idea"}
    assert "waiting for the owner" in (await T.run_tool(c, "propose", ask))[1]
    assert await alertroute.enabled(pg_pool)  # a card changes nothing
    await alertroute.switch(pg_pool, False, "user:x")
    assert "already" in (await T.run_tool(c, "propose", ask))[1]
    assert "are sent (change" in (await T.run_tool(c, "strong_alerts_only", why))[1]
    cid = await pg_pool.fetchval("SELECT max(id) FROM jarvis_changes")
    assert await changes.adds_risk(pg_pool, await pg_pool.fetchrow(
        "SELECT * FROM jarvis_changes WHERE id = $1", cid)) is None  # fmt: skip
    assert (await changes.undo(pg_pool, cid, "user:x"))[0]
    assert not await alertroute.enabled(pg_pool)

"""The reviewer agent on a real database: every trade (live from fills, paper from bot_trades)
gets an AI review at open and at close, kept in the journal; closed trades first; a daily cap;
a failed review is retried later, not hammered; reviews of live and autopilot trades are
posted; the daily digest says what to change."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

from anthropic.types.beta import BetaTextBlock

from engine.agents.reviewer import ReviewerAgent
from engine.analysis import tradereview as tr
from engine.common import jsonx
from engine.common.config import Settings
from engine.common.trading.streams import ALERTS

NOW = datetime.now(UTC)
REVIEW = {
    "grade": "B",
    "verdict": "Good trend entry at the zone; the stop was a little tight.",
    "analysis": "- With the 4h up trend\n- Stop 0.6 ATR below the zone",
    "improve": "Widen the stop to 1 ATR below the zone.",
    "tags": ["with_trend", "stop_too_tight", "not_a_tag"],
}


class FakeClaude:
    def __init__(self, reply=None, fail=False):
        self.calls = []
        self.reply, self.fail = reply or REVIEW, fail
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kw):
        self.calls.append(kw)
        if self.fail:
            return SimpleNamespace(stop_reason="refusal", model=kw["model"], content=[])
        text = jsonx.dumps(self.reply).decode()
        return SimpleNamespace(
            stop_reason="end_turn",
            model=kw["model"],
            content=[BetaTextBlock(type="text", text=text, citations=None)],
            usage=SimpleNamespace(input_tokens=2000, output_tokens=500),
        )


def settings(**kw):
    # no daily digest unless a test asks for one (the clock is real: after 19:00 UTC it would run)
    kw.setdefault("ai_review_digest_utc", "")
    return Settings(anthropic_api_key="test-key", **kw)


async def trades(pool):
    await pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, '{}')"
    )
    # a live trade from fills: bought 2, sold 2 (closed)
    for fid, side, px, ago in (("L1", "buy", 50_000, 90), ("L2", "sell", 50_400, 30)):
        await pool.execute(
            "INSERT INTO fills (fill_id, origin, symbol, side, size, price, role, ts)"
            " VALUES ($1, 'manual', 'BTCUSD', $2, 2, $3, 'taker', $4)",
            fid, side, px, NOW - timedelta(minutes=ago),
        )  # fmt: skip
    # paper: an open strategy trade and a closed autopilot trade
    for strat, closed, pnl, r in (("ob_zones", None, None, None),
                                  ("autopilot", NOW - timedelta(minutes=5), -5, -1)):  # fmt: skip
        await pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, filled_at, closed_at, exit_price,"
            " result, pnl_usd, r_mult, context) VALUES ('paper', $1, 'BTCUSD', 'buy', 10, 50000,"
            " 49500, 51500, 5, $2, $3, $3, $4, $5, $6, $7, $8, $9::jsonb)",
            strat, f"s-{strat}", NOW - timedelta(hours=1), closed,
            49_500 if closed else None, "sl" if closed else None, pnl, r,
            '{"setup_name": "OB zone idea", "trend_4h": "up"}',
        )  # fmt: skip


async def test_reviews_every_trade_closed_first_and_posts_live_and_autopilot(pg_pool, bus):
    await trades(pg_pool)
    fake = FakeClaude()
    agent = ReviewerAgent(settings(), pg_pool, bus, client=fake)
    todo = await agent.todo(NOW)
    assert [(p, ph, f["key"][:6]) for p, ph, f in todo] == [
        (0, "close", "L1"),
        (1, "close", "paper:"),
        (5, "open", "paper:"),
    ]
    assert await agent.cycle(NOW) == 3
    rows = await pg_pool.fetch("SELECT * FROM trade_reviews ORDER BY id")
    assert [(r["mode"], r["phase"]) for r in rows] == [
        ("live", "close"),
        ("paper", "close"),
        ("paper", "open"),
    ]
    live, auto, _ = rows
    assert live["trade_key"] == "L1" and live["grade"] == "B"
    assert live["tags"] == ["with_trend", "stop_too_tight"]  # unknown tags dropped
    assert auto["strategy"] == "autopilot" and float(auto["r_mult"]) == -1
    # what Claude was sent: the trade's facts as data, a fixed schema, no tools
    kw = fake.calls[0]
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert kw["output_config"]["effort"] == "low" and "tools" not in kw
    assert kw["fallbacks"] == "default" and "never say or imply that you did" in kw["system"]
    content = kw["messages"][0]["content"]
    assert content.startswith("<data>") and "Phase: close" in content
    assert "Trade L1 (live, manual): BUY 2 BTCUSD @ 50,000" in content
    # the autopilot trade was reviewed with its own journal context
    assert "OB zone idea" in fake.calls[1]["messages"][0]["content"]
    # nothing left; live + autopilot posted, the strategy's open review kept in the journal only
    assert await agent.todo(NOW) == []
    posted = [(k, d) for _, k, d in await bus.read(ALERTS)]
    assert [k for k, _ in posted] == ["trade.review", "trade.review"]
    assert "REVIEW BTCUSD BUY closed (live): B." in posted[0][1]["title"]
    assert posted[1][1]["note"] == "Improve: Widen the stop to 1 ATR below the zone."


async def test_cap_retry_later_and_daily_digest(pg_pool, bus):
    await trades(pg_pool)
    # a failed review is not retried for 30 min
    agent = ReviewerAgent(settings(), pg_pool, bus, client=FakeClaude(fail=True))
    assert await agent.cycle(NOW) == 0
    assert agent.stats["failed"] == 3
    again = ReviewerAgent(settings(), pg_pool, bus, client=FakeClaude())
    assert await again.cycle(NOW) == 0  # all three wait for their retry
    await bus.redis.delete(*await bus.redis.keys(f"{bus.prefix}reviewer:fail:*"))
    # the daily cap
    capped = ReviewerAgent(settings(ai_review_daily_limit=1), pg_pool, bus, client=FakeClaude())
    assert await capped.cycle(NOW) == 1 and await capped.cycle(NOW) == 0
    # the digest: once a day, after its time, stored and posted
    d = {"summary": "Trend entries work; tight stops cost 3R.",
         "changes": [{"what": "Stop at 1 ATR", "why": "3 of 3 stops were hit by noise",
                      "where": "ob_zones"}],
         "keep": "Trading with the 4h trend."}  # fmt: skip
    dg = ReviewerAgent(settings(ai_review_digest_utc="00:00"), pg_pool, bus, client=FakeClaude(d))
    out = await dg.maybe_digest(NOW)
    assert out is not None and "1. Stop at 1 ATR (ob_zones)" in out["text"]
    assert out["tally"]["trades"] == 1 and out["tally"]["grades"] == {"B": 1}
    assert await dg.maybe_digest(NOW) is None  # once a day
    row = await pg_pool.fetchrow("SELECT * FROM improvement_digests")
    assert row["trades"] == 1 and "Keep: Trading with the 4h trend." in row["text"]
    kinds = [k for _, k, _ in await bus.read(ALERTS)]
    assert "trade.digest" in kinds
    # the next review sees the digest and the earlier review of the strategy
    facts = await tr.facts_for_key(pg_pool, "L1")
    assert facts is not None and facts["mode"] == "live" and facts["closed_at"] is not None
    hist = await tr.history_text(pg_pool, "manual", "BTCUSD", "other")
    assert "Earlier reviews" in hist and "Latest weekly digest" in hist


async def test_off_without_key(pg_pool, bus):
    agent = ReviewerAgent(Settings(anthropic_api_key=""), pg_pool, bus)
    assert not agent.on


async def test_a_live_trade_review_sees_the_stop_and_target_on_delta(pg_pool, bus):
    """A stop-loss set on Delta (a bracket, the guard's position bracket, or by hand) reaches the
    reviewer: the stop, the target, the risk; an old stop of an earlier trade does not."""
    await trades(pg_pool)
    fake = FakeClaude()
    agent = ReviewerAgent(settings(), pg_pool, bus, client=fake)
    # without any: the reviewer is told there was none
    (f, *_) = [f for _, _, f in await agent.todo(NOW) if f["key"] == "L1"]
    assert f["stop_orders"] == ["none: no stop-loss or take-profit order on Delta during the trade"]
    assert "stop_loss" not in f
    for oid, kind, px, state, made, upd in (
        (1, "stop_loss_order", 49_000, "cancelled", 200, 180),  # an earlier trade's: not this one
        (2, "stop_loss_order", 49_800, "cancelled", 85, 30),  # cancelled when the TP filled
        (3, "take_profit_order", 50_400, "closed", 85, 30),
    ):
        await pg_pool.execute(
            "INSERT INTO orders (id, origin, symbol, side, order_type, stop_order_type, size,"
            " stop_price, state, bracket_order, raw, created_at, updated_at)"
            " VALUES ($1, 'manual', 'BTCUSD', 'sell', 'market_order', $2, 2, $3, $4, true, '{}',"
            " $5, $6)",
            oid, kind, px, state, NOW - timedelta(minutes=made), NOW - timedelta(minutes=upd),
        )  # fmt: skip
    (f, *_) = [f for _, _, f in await agent.todo(NOW) if f["key"] == "L1"]
    assert f["stop_loss"] == 49_800 and f["take_profit"] == 50_400
    assert f["risk_points"] == 200 and float(f["risk_usd"]) == 0.4  # 200 pts x 2 x 0.001 BTC
    assert [s.split(" (")[0] for s in f["stop_orders"]] == ["SL 49800 for 2", "TP 50400 for 2"]
    text = tr.facts_text(f)
    assert "Stop 49,800, target 50,400, risk 0.4 USD (200 points)" in text
    assert "stop-loss / take-profit orders on Delta: SL 49800 for 2 (cancelled" in text
    # the journal's facts for the same key (Ask about this trade) see it too
    assert (await tr.facts_for_key(pg_pool, "L1"))["stop_loss"] == 49_800

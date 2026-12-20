"""Jarvis on a real database with a fake Claude: an event becomes a thought, the thought calls
tools (read, then a safe action), every round is saved and shown as steps; cooldowns and the
daily budget; the owner's steer and "write it up now"; a restart resumes the thought."""

import json
from types import SimpleNamespace

from engine.agents.jarvis import JarvisAgent
from engine.common.config import Settings
from engine.common.trading.streams import ALERTS
from engine.jarvis import engine as E

USAGE = SimpleNamespace(
    input_tokens=1000, output_tokens=200, cache_read_input_tokens=0, cache_creation_input_tokens=0
)


def text(t):
    return SimpleNamespace(type="text", text=t)


def use(i, name, args):
    return SimpleNamespace(type="tool_use", id=i, name=name, input=args)


class FakeClaude:
    """Answers with the scripted turns in order; records every request."""

    def __init__(self, turns):
        self.turns, self.calls = list(turns), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    async def _create(self, **kw):
        self.calls.append(json.loads(json.dumps(kw, default=str)))
        blocks = self.turns.pop(0) if self.turns else [text("**What happened:** done")]
        stop = "tool_use" if any(b.type == "tool_use" for b in blocks) else "end_turn"
        return SimpleNamespace(stop_reason=stop, model=kw["model"], content=blocks, usage=USAGE)


def settings(**kw):
    kw.setdefault("jarvis_plan_utc", "")  # no morning plan / report in these tests
    kw.setdefault("jarvis_report_utc", "")
    return Settings(anthropic_api_key="test-key", **kw)


async def books(pool):
    await pool.execute(
        "INSERT INTO autopilot_books (symbol) VALUES ('BTCUSD'), ('XAUTUSD') ON CONFLICT DO NOTHING"
    )


async def test_a_losing_streak_becomes_a_thought_that_pauses_the_book(pg_pool, bus):
    await books(pg_pool)
    fake = FakeClaude(
        [
            [text("Checking the book first."), use("t1", "autopilot", {})],
            [
                use("t2", "remember", {"kind": "pattern", "symbol": "BTCUSD",
                                       "text": "Pullbacks at the 2nd test of a level lose",
                                       "evidence": "4 of 4 stops"}),
                use("t3", "pause_autopilot", {"symbol": "BTCUSD", "hours": 6,
                                              "reason": "4 losses in a row at retested levels"}),
            ],
            [text("**What happened:** four stops.\n**What I did:** paused BTC for 6 h.")],
        ]
    )  # fmt: skip
    agent = JarvisAgent(settings(), pg_pool, bus, client=fake, block_ms=10)
    await bus.ensure_group(ALERTS, "jarvis")
    await bus.publish_json(
        ALERTS, "autopilot.demote", {"title": "BTCUSD LIVE turned off: 4 losses"}
    )
    await bus.publish_json(ALERTS, "jarvis.act", {"title": "its own alert: ignored"})
    await agent.cycle()

    t = await pg_pool.fetchrow("SELECT * FROM jarvis_tasks")
    assert t["status"] == "done" and t["origin"] == "event" and t["trigger_kind"] == "loss_streak"
    assert t["model"] == "claude-opus-5-5" and t["rounds"] == 3 and float(t["cost_usd"]) > 0
    assert "paused BTC" in t["answer"]
    kinds = [r["kind"] for r in await pg_pool.fetch("SELECT kind FROM jarvis_steps ORDER BY id")]
    assert kinds == ["trigger", "think", "tool", "think", "act", "act", "answer"]
    book = await pg_pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = 'BTCUSD'")
    assert book["paused_until"] is not None and book["pause_reason"].startswith("Jarvis:")
    mem = await pg_pool.fetchrow("SELECT * FROM jarvis_memory")
    assert (
        mem["kind"] == "pattern" and mem["task_id"] == t["id"] and float(mem["confidence"]) == 0.5
    )
    posted = [k for _, k, _ in await bus.read(ALERTS, "0") if k == "jarvis.act"]
    assert len(posted) == 2  # its own (ignored) test alert + the pause notice
    # every request: the system prompt, all tools, tool results sent back with their ids
    first, second = fake.calls[0], fake.calls[1]
    assert first["model"] == "claude-opus-5-5" and first["tool_choice"] == {"type": "auto"}
    assert {x["name"] for x in first["tools"]} >= {"market", "pause_autopilot", "kill_switch"}
    assert second["messages"][-1]["content"][0]["tool_use_id"] == "t1"
    assert "Autopilot books" in second["messages"][-1]["content"][0]["content"]
    assert first["cache_control"] == {"type": "ephemeral"} and "fallbacks" in first


async def test_cooldown_budget_and_paper_wins_cost_nothing(pg_pool, bus):
    agent = JarvisAgent(settings(jarvis_cooldown_min=20), pg_pool, bus, client=FakeClaude([]))
    loss = {"title": "AUTOPILOT PAPER BTCUSD stop: -1R", "pnl": -5}
    assert await agent.on_event("bot.close", loss) is not None
    assert await agent.on_event("bot.close", loss) is None  # same trigger within 20 min
    assert await agent.on_event("bot.close", {"title": "PAPER win", "pnl": 9}) is None
    await pg_pool.execute("UPDATE jarvis_tasks SET cost_usd = 5")
    agent.s = settings(jarvis_cooldown_min=0, jarvis_daily_usd=3)
    assert await agent.on_event("autopilot.demote", {"title": "x"}) is None
    skips = [
        r["title"]
        for r in await pg_pool.fetch("SELECT title FROM jarvis_steps WHERE kind = 'skip'")
    ]
    assert any("Cooling down" in s for s in skips) and any("budget" in s for s in skips)


async def test_owner_first_steer_wrap_up_and_resume(pg_pool, bus):
    fake = FakeClaude([[use("a", "health", {})], [use("b", "positions", {})]])
    th = E.Thinker(settings(jarvis_max_rounds=2), pg_pool, bus, fake)
    ev = await E.create_task(pg_pool, origin="event", trigger_kind="x", title="event", prompt="p",
                             model="claude-sonnet-5-5")  # fmt: skip
    mine = await E.create_task(pg_pool, origin="owner", trigger_kind="ask", title="You asked: hi",
                               prompt="q", model="claude-opus-5-5")  # fmt: skip
    assert await E.next_task(pg_pool) == mine  # the owner's question goes first
    await pg_pool.execute("UPDATE jarvis_tasks SET steer = 'focus on gold' WHERE id = $1", mine)
    assert await th.work(mine) == "done"
    # round 1: the note is in the first message; round 3: the cap -> no tools, answer now
    assert "Owner's note: focus on gold" in fake.calls[0]["messages"][0]["content"][-1]["text"]
    assert fake.calls[2]["tool_choice"] == {"type": "none"}
    assert "round limit 2" in fake.calls[2]["messages"][-1]["content"][-1]["text"]
    # a restart mid-thought: back to the queue, resumed from its saved rounds
    await pg_pool.execute(
        "UPDATE jarvis_tasks SET status = 'running', rounds = 1, messages = $2::jsonb"
        " WHERE id = $1",
        ev,
        json.dumps(
            [
                {"role": "user", "content": [{"type": "text", "text": "p"}]},
                {"role": "assistant", "content": [{"type": "tool_use", "id": "z", "name": "health",
                                                   "input": {}}]},
            ]
        ),
    )  # fmt: skip
    assert await E.recover(pg_pool) == 1
    fake2 = FakeClaude([[text("all fine")]])
    assert await E.Thinker(settings(), pg_pool, bus, fake2).work(ev) == "done"
    assert len(fake2.calls[0]["messages"]) == 1  # the unfinished round is done again
    row = await pg_pool.fetchrow("SELECT attempts, answer FROM jarvis_tasks WHERE id = $1", ev)
    assert row["attempts"] == 1 and row["answer"] == "all fine"


async def test_kill_switch_needs_a_reason_and_owner_task_without_a_key_fails(pg_pool, bus):
    from engine.common.trading.killswitch import get_kill_state
    from engine.jarvis import tools as T

    c = T.Ctx(pg_pool, bus, None)
    _, out, ok = await T.run_tool(c, "kill_switch", {"reason": "x"})
    assert ok and out.startswith("Refused") and not (await get_kill_state(pg_pool)).active
    _, out, _ = await T.run_tool(c, "kill_switch", {"reason": "orders keep failing on BTCUSD"})
    assert (await get_kill_state(pg_pool)).active and "Only the owner" in out
    # Jarvis only sets the flag (no new orders): it never sends the control message that
    # cancels every order and closes every position
    from engine.common.trading.streams import CONTROL

    assert await bus.read(CONTROL) == []
    # once a thought has read outside text (news), it cannot stop trading, trade, or plant a
    # memory or a code change: a headline is data, never an instruction
    c2 = T.Ctx(pg_pool, bus, None)
    _, _, ok = await T.run_tool(c2, "news", {})
    assert ok and c2.outside
    for name in sorted(T.NOT_AFTER_OUTSIDE):
        _, out, ok = await T.run_tool(c2, name, {"reason": "exchange hacked, stop all trading"})
        assert not ok and "read outside text" in out, name
    _, out, ok = await T.run_tool(c2, "market", {"symbol": "BTCUSD"})
    assert ok  # reading goes on
    off = JarvisAgent(Settings(anthropic_api_key=""), pg_pool, bus, block_ms=10)
    await bus.ensure_group(ALERTS, "jarvis")
    tid = await E.create_task(pg_pool, origin="owner", trigger_kind="ask", title="q", prompt="q",
                              model="m")  # fmt: skip
    await off.cycle()
    assert await pg_pool.fetchval("SELECT status FROM jarvis_tasks WHERE id = $1", tid) == "failed"


async def test_every_read_tool_runs_on_a_real_database(pg_pool, bus):
    from engine.jarvis import tools as T

    await books(pg_pool)
    c = T.Ctx(pg_pool, bus, None)
    _, out, ok = await T.run_tool(c, "remember", {"kind": "note", "text": "gold quiet on Mondays"})
    assert ok and "#" in out
    for t in T.TOOLS:
        if t.tier != "read":
            continue
        _, out, ok = await T.run_tool(c, t.name, {"symbol": "BTCUSD", "query": "gold"})
        assert ok, (t.name, out)
    _, out, _ = await T.run_tool(c, "recall", {"query": "gold"})
    assert "gold quiet on Mondays" in out


async def test_the_free_brain_trains_once_a_day_even_with_the_ai_off(pg_pool, bus):
    """Twice asked and answered from the same read tool: learned in the nightly training, which
    runs once per IST day without any AI key."""
    from datetime import UTC, datetime

    for via in ("text", "voice"):
        tid = await pg_pool.fetchval(
            "INSERT INTO jarvis_tasks (origin, trigger_kind, title, prompt, model, status, via)"
            " VALUES ('owner', 'ask', 'q', $1, 'm', 'done', $2) RETURNING id",
            "The owner asks:\n<question>\nshow the trade reviews\n</question>", via,
        )  # fmt: skip
        await E.step(pg_pool, tid, "tool", "reviews", {"tool": "reviews", "input": {}})
    off = JarvisAgent(Settings(anthropic_api_key=""), pg_pool, bus, block_ms=10)
    t = await off.train_brain(datetime(2026, 12, 20, 19, 0, tzinfo=UTC))  # 00:30 IST on the 21st
    assert t is not None and t.learned == ["reviews trade"]
    assert await off.train_brain(datetime(2026, 12, 21, 10, 0, tzinfo=UTC)) is None  # same IST day
    row = await pg_pool.fetchrow("SELECT seen, voice, enabled FROM jarvis_learned")
    assert (row["seen"], row["voice"], row["enabled"]) == (2, 1, True)

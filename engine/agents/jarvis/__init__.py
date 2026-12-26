"""Jarvis agent: watches the ALERTS stream, turns events into thoughts, works them one at a time.

- Reads ALERTS with its own consumer group; triggers.match decides (no AI) whether an event is
  worth a thought; a cooldown per trigger name (JARVIS_COOLDOWN_MIN) and the daily budget
  (JARVIS_DAILY_USD) keep it cheap. Skipped triggers are logged as 'skip' steps.
- Owner questions (POST /jarvis/ask) are queued tasks too and go first.
- One task at a time (engine.Thinker); a restart resumes running tasks (engine.recover).
- Heartbeat `health:jarvis` carries what it is doing now, for the page's core.
- Every day: the morning plan (JARVIS_PLAN_UTC, 08:30 IST) and the evening report
  (JARVIS_REPORT_UTC, 23:30 IST), both after re-checking every pattern on the new trades
  (engine/jarvis/learn.py: patterns become rules or are retired). Answers to the plan, the
  report, Mattermost `/jarvis` questions and thoughts that acted are posted (`jarvis.answer`).

- Its own book (engine/jarvis/book.py): follows its live trades, says "I'm ready" when the paper
  record passes the readiness checks; live orders only after the owner turned the book live.
- The owner's own positions: checks each new one (position.opened) and gives heads-ups (no
  stop, near the stop / target) from the watch; the app reads them aloud.
- The backtest lab (engine/jarvis/lab.py): a queued "backtest everything" run is started in its
  own process (`python -m engine.jarvis.lab <id>`, so Jarvis keeps answering); when it ends,
  the result is posted (`jarvis.backtest`) and the app says it aloud.

No Delta keys: its one order path is take_trade, an intent through Risk -> Execution.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import ideadesk, research
from engine.common import claudecli
from engine.common.bus import RedisBus
from engine.common.config import Settings
from engine.common.trading.streams import ALERTS
from engine.jarvis import book, brain, lab, learn, triggers, watch
from engine.jarvis import engine as E

log = logging.getLogger("jarvis")
AGENT = "jarvis"
GROUP = "jarvis"
PLAN = (
    "Morning plan for the owner. Start with the daily_check playbook (regime and circuit"
    " breaker -> posture per symbol). For bitcoin (BTCUSD) and gold (XAUTUSD): the 4h trend and the"
    " key levels that matter today, what the market journal's calls are worth lately, the"
    " autopilot books (paused? losing?), open trades, and news / economic events today. Then:"
    " what you will watch today and the one or two things the owner should decide, if any."
    " Use your rules. If a setup is ready now, take it in your book (take_trade); look at"
    " my_book for your record. Answer format: **Bitcoin:** ... **Gold:** ... **Today I watch:** ..."
    " **For you:** ..."
)
REPORT = (
    "Evening report for the owner. What happened today: the trades and R per book, what went"
    " right and wrong (use the reviews), what you did (my_day), and what you learned (the"
    " learning check below). Save any new pattern you see, with a check. End with at most three"
    " concrete things to build or change next, each with the evidence; add each one with"
    " suggest_build (the owner's list for the next build session)."
    " Answer format: **Today:** ... **What I did:** ... **What I learned:** ..."
    " **Build next:** 1. ... 2. ... 3. ..."
)


LATE_H = 3  # a plan / report more than this late (e.g. after a deploy) is skipped for the day


def _due(now: datetime, at: str) -> bool:
    """`at` ("HH:MM" UTC) has passed today, by less than LATE_H hours."""
    try:
        h, m = (int(x) for x in at.split(":"))
    except ValueError:
        return False
    late = now.hour * 60 + now.minute - (h * 60 + m)
    return 0 <= late < LATE_H * 60


class JarvisAgent:
    def __init__(
        self, settings: Settings, pool: Any, bus: RedisBus, client: Any = None, block_ms: int = 1000
    ) -> None:
        self.s, self.pool, self.bus, self.block_ms = settings, pool, bus, block_ms
        self.thinker = E.Thinker(settings, pool, bus, client, on_state=self._beat)
        self.client = client
        self.now: dict[str, Any] = {"state": "watching"}
        self.stats: dict[str, Any] = {"events": 0, "triggers": 0, "skipped": 0, "tasks": 0}
        self._stop = False
        self.watch = watch.ChartWatch(pool, bus.redis, bus.prefix, settings)
        self._watched = 0.0
        self._booked = 0.0
        self._lab: tuple[int, Any] | None = None  # (run id, its process)
        self._lab_checked = 0.0
        self._research: asyncio.Task[None] | None = None
        self._desk: tuple[int, Any] | None = None  # (run id, its process)
        self._desk_checked = 0.0

    @property
    def on(self) -> bool:
        return self.s.jarvis_enabled and bool(claudecli.ai_on(self.s) or self.client)

    async def _beat(self, now: dict[str, Any] | None = None) -> None:
        if now is not None:
            self.now = now
        await self.bus.heartbeat(
            AGENT,
            {
                "agent": AGENT,
                "ts": time.time(),
                "on": self.on,
                **self.now,
                **self.stats,
                "spent_today": round(await E.spent_today(self.pool), 4),
                "budget": self.s.jarvis_daily_usd,
            },
            ttl_s=max(30, int(self.s.jarvis_max_minutes * 60) + 30),
        )

    async def _cool(self, name: str) -> bool:
        ttl = self.s.jarvis_cooldown_min * 60
        if ttl <= 0:
            return True
        key = f"{self.bus.prefix}jarvis:cool:{name}"
        return bool(await self.bus.redis.set(key, "1", nx=True, ex=ttl))

    async def on_event(self, kind: str, data: dict[str, Any], alert_id: str = "") -> int | None:
        """Maybe queue a task for one alert. Returns the task id, or None. An alert Jarvis
        could comment on but won't (off, cooldown, budget, not the owner's) is passed back to
        the alert agent at once, so its plain message is not held for nothing."""
        tid = await self._on_event(kind, data, alert_id)
        if tid is None and alert_id and triggers.comments_on(kind, data):
            await self.pass_alert(alert_id)
        return tid

    async def pass_alert(self, alert_id: str) -> None:
        await self.bus.publish_json(ALERTS, "jarvis.pass", {"for_alert": alert_id})

    async def _alert_of(self, tid: int) -> str:
        v = await self.pool.fetchval(
            "SELECT detail->>'alert_id' FROM jarvis_steps WHERE task_id = $1 AND kind = 'trigger'"
            " ORDER BY id LIMIT 1",
            tid,
        )
        return str(v or "")

    async def _on_event(self, kind: str, data: dict[str, Any], alert_id: str) -> int | None:
        self.stats["events"] += 1
        t = triggers.match(kind, data)
        if t is not None and t.name.startswith("setup_") and not self.s.jarvis_setup_review:
            return None
        if t is not None and t.name.startswith(("position_", "pos_")):
            if not self.s.jarvis_positions or await watch.held_by_bot(
                self.pool, str(data.get("symbol") or "")
            ):
                return None  # a bot's / the autopilot's / its own: covered elsewhere
        if t is None or not self.on:
            return None
        if await E.spent_today(self.pool) >= self.s.jarvis_daily_usd:
            self.stats["skipped"] += 1
            await E.step(
                self.pool, None, "skip", f"Over today's budget, not thinking about: {t.title}"
            )
            return None
        if not await self._cool(t.name):
            self.stats["skipped"] += 1
            await E.step(self.pool, None, "skip", f"Cooling down ({t.name}): {t.title}")
            return None
        self.stats["triggers"] += 1
        model = triggers.model_for(t, self.s.jarvis_model, self.s.jarvis_deep_model)
        return await E.create_task(
            self.pool, origin="event", trigger_kind=t.name, title=t.title, prompt=t.prompt,
            model=model, detail={"alert": kind, **({"alert_id": alert_id} if alert_id else {}),
                                 **{k: data[k] for k in ("trade_id", "symbol", "strategy")
                                    if k in data}},
        )  # fmt: skip

    async def schedules(self, now: datetime | None = None) -> int | None:
        """The morning plan and the evening report, once a day each (after their UTC time)."""
        if not self.on:
            return None
        now = now or datetime.now(UTC)
        for name, at, prompt in (
            ("plan", self.s.jarvis_plan_utc.strip(), PLAN),
            ("report", self.s.jarvis_report_utc.strip(), REPORT),
        ):
            if not at or not _due(now, at):
                continue
            flag = f"{self.bus.prefix}jarvis:{name}:{now:%Y-%m-%d}"
            if not await self.bus.redis.set(flag, "1", nx=True, ex=2 * 86400):
                continue
            changes = await self.learn()
            title = ("Morning plan" if name == "plan" else "Evening report") + f" {now:%d %b}"
            if await E.spent_today(self.pool, now) >= self.s.jarvis_daily_usd:
                await E.step(self.pool, None, "skip", f"Over today's budget: no {title.lower()}")
                continue
            check = "\n".join(c.line() for c in changes) or "No pattern had new trades to check."
            extra = ""
            if name == "plan":  # last night's research: mention what held, in plain words
                extra = (
                    "\n\nLast night's research (tested ideas):\n"
                    + research.text(await research.latest(self.pool))[:3000]
                )
            return await E.create_task(
                self.pool, origin="schedule", trigger_kind=name, title=title,
                prompt=f"{prompt}\n\nLearning check tonight:\n{check}{extra}",
                model=self.s.jarvis_deep_model,
            )  # fmt: skip
        return None

    async def watch_charts(self, now: float | None = None) -> list[int]:
        """Once a minute: the chart watch's events, each through the usual trigger path."""
        now = time.time() if now is None else now
        if not (self.on and self.s.jarvis_watch) or now - self._watched < 60:
            return []
        self._watched = now
        out = []
        for ev in await self.watch.tick(now):
            tid = await self.on_event(ev.kind, ev.data)
            if tid is not None:
                out.append(tid)
        return out

    async def keep_book(self, now: float | None = None) -> None:
        """Every 15 s: follow its live trades (fills, closes, losses -> paper); every 10 min
        (in the same pass): grade the chart debates and say "I'm ready" when the paper record
        passes (rules, no AI)."""
        now = time.time() if now is None else now
        if now - self._booked < 15:
            return
        first = self._booked == 0.0
        self._booked = now
        await book.sync_live(self.pool, self.bus)
        if first or int(now) // 600 != int(now - 15) // 600:
            await book.grade_debates(self.pool)  # chart debates: what the price did next
            pid = await book.propose_ready(self.pool, self.bus)
            if pid is not None:
                await E.step(
                    self.pool,
                    None,
                    "act",
                    "My paper record passed every readiness"
                    " check: I asked the owner to turn my book live",
                    {"proposal": pid},
                )

    async def keep_lab(self, now: float | None = None) -> int | None:
        """Every 5 s: start the next queued backtest in its own process; when it ends, post the
        result. Returns the id of a run that just finished."""
        now = time.time() if now is None else now
        if now - self._lab_checked < 5:
            return None
        self._lab_checked = now
        if self._lab is not None:
            rid, proc = self._lab
            if proc.returncode is None:
                return None
            self._lab = None
            await self.pool.execute(  # a crashed process leaves the row running
                "UPDATE jarvis_backtests SET status = 'failed', finished_at = now(),"
                " error = 'the backtest process stopped' WHERE id = $1 AND status = 'running'",
                rid,
            )
            await self.lab_done(rid)
            return rid
        rid = await self.pool.fetchval(
            "SELECT id FROM jarvis_backtests WHERE status = 'queued' ORDER BY id LIMIT 1"
        )
        if rid is None:
            return None
        proc = await asyncio.create_subprocess_exec(sys.executable, "-m", "engine.jarvis.lab",
                                                    str(rid))  # fmt: skip
        self._lab = (int(rid), proc)
        await E.step(self.pool, None, "act", f"Backtesting every strategy (run #{rid})",
                     {"backtest": rid})  # fmt: skip
        return None

    async def keep_research(self, now: datetime | None = None) -> None:
        """The nightly research session on spare plan usage (engine/analysis/research.py), in
        the background: two AI rounds take minutes and Jarvis must keep answering."""
        if not self.on or (self._research is not None and not self._research.done()):
            return
        now = now or datetime.now(UTC)
        if not research.due(now):
            return

        async def go() -> None:
            try:
                run = await research.maybe_run(self.s, self.pool, self.bus.redis, self.bus.prefix,
                                               self.client, now)  # fmt: skip
                if run is None or run["status"] != "done":
                    return
                full = research.text(await research.latest(self.pool))
                await E.step(self.pool, None, "learn", full.split("\n")[0][:300],
                             {"research": run["id"]})  # fmt: skip
                await self.bus.publish_json(ALERTS, "jarvis.research", {
                    "severity": "info", "agent": f"jarvis:research:{run['id']}",
                    "title": f"JARVIS · research: {run['note']}", "note": full,
                })  # fmt: skip
            except Exception:
                log.exception("jarvis research failed")

        self._research = asyncio.create_task(go())

    async def keep_desk(self, now: datetime | None = None) -> int | None:
        """Claude's idea desk (engine/analysis/ideadesk.py): tonight's session, or one the owner
        or Jarvis asked for, in its own process (testing is heavy). When it ends, post what came
        of it. Returns the id of a run that just finished."""
        now = now or datetime.now(UTC)
        if now.timestamp() - self._desk_checked < 10:
            return None
        self._desk_checked = now.timestamp()
        if self._desk is not None:
            rid, proc = self._desk
            if proc.returncode is None:
                return None
            self._desk = None
            await self.desk_done(rid)
            return rid
        if not self.on:
            return None
        new = await ideadesk.next_run(self.pool, self.bus.redis, self.bus.prefix, now)
        if new is not None:
            self._desk = (new, await asyncio.create_subprocess_exec(
                sys.executable, "-m", "engine.analysis.ideadesk", str(new)))  # fmt: skip
            await E.step(self.pool, None, "act", "Claude is reading the charts for new strategies",
                         {"desk": new})  # fmt: skip
        return None

    async def desk_done(self, rid: int) -> None:
        await self.pool.execute(  # a crashed process leaves the row running
            "UPDATE desk_runs SET status = 'failed', note = 'the session stopped',"
            " finished_at = now() WHERE id = $1 AND status = 'running'", rid,
        )  # fmt: skip
        r = await self.pool.fetchrow("SELECT status, note FROM desk_runs WHERE id = $1", rid)
        ok = r["status"] == "done"
        passed = await self.pool.fetch(
            "SELECT id, title, symbol, status FROM desk_ideas WHERE run_id = $1"
            " AND status IN ('waiting', 'paper') ORDER BY id", rid,
        )  # fmt: skip
        lines = [r["note"]] + [
            f"✅ #{i['id']} {i['title']} ({i['symbol']}): {ideadesk.SAYS[i['status']]}"
            for i in passed
        ]
        await E.step(self.pool, None, "learn" if ok else "error",
                     f"Idea desk: {r['note']}"[:300], {"desk": rid})  # fmt: skip
        await self.bus.publish_json(ALERTS, "jarvis.desk", {
            "severity": "info", "agent": f"jarvis:desk:{rid}",
            "title": "JARVIS · Claude's new strategies: " + (
                f"{len(passed)} go to paper" if passed else "none held this time" if ok
                else "the session failed"),
            "note": "\n".join(lines),
        })  # fmt: skip

    async def lab_done(self, rid: int) -> None:
        r = await lab.latest(self.pool, rid)
        if r is None:
            return
        ok = r["status"] == "done"
        text = r["summary"] if ok else f"Backtest #{rid} failed: {r['error']}"
        await E.step(self.pool, None, "learn" if ok else "error", text[:300], {"backtest": rid})
        await self.bus.publish_json(ALERTS, "jarvis.backtest", {
            "severity": "important", "agent": f"jarvis:backtest:{rid}",
            "title": f"JARVIS · backtest #{rid} {'done' if ok else 'failed'}", "note": text,
            "backtest": rid,
        })  # fmt: skip

    async def train_brain(self, now: datetime | None = None) -> brain.Trained | None:
        """Once a day, at the first cycle after midnight IST: the free brain learns from the
        questions so far (brain.train: code only, no AI, so it runs even with Jarvis off)."""
        now = now or datetime.now(UTC)
        day = (now + timedelta(hours=5, minutes=30)).date()
        flag = f"{self.bus.prefix}jarvis:train:{day:%Y-%m-%d}"
        if not await self.bus.redis.set(flag, "1", nx=True, ex=2 * 86400):
            return None
        t = await brain.train(self.pool, now)
        await self.bus.redis.set(f"{self.bus.prefix}jarvis:trained", now.isoformat())
        if t.learned or t.refreshed:  # a quiet night writes nothing to the feed
            await E.step(self.pool, None, "learn", t.line(), {"learned": t.learned})
        return t

    async def learn(self) -> list[learn.Change]:
        changes = await learn.update_all(self.pool)
        for c in changes:
            await E.step(self.pool, None, "learn", c.line(), {"id": c.id, "became": c.became,
                         "samples": c.samples, "agree": c.agree, "confidence": c.new})  # fmt: skip
        return changes

    async def post(self, tid: int) -> bool:
        """Post the answer of a plan / report / Mattermost question / thought that acted."""
        t = await self.pool.fetchrow("SELECT * FROM jarvis_tasks WHERE id = $1", tid)
        alert_id = await self._alert_of(tid) if t is not None else ""
        if t is None or t["status"] != "done" or not t["answer"]:
            if alert_id:  # no view after all: the plain alert goes out now
                await self.pass_alert(alert_id)
            return False
        acted = await self.pool.fetchval(
            "SELECT count(*) FROM jarvis_steps WHERE task_id = $1 AND kind = 'act'", tid
        )
        by = str(t["created_by"])
        kind = str(t["trigger_kind"] or "")
        # the owner asked to hear these (position heads-ups are also read aloud in the app)
        verdict = kind.startswith(triggers.VERDICT)
        if not (t["origin"] == "schedule" or by.startswith("mattermost:") or acted or verdict):
            return False
        title = str(t["title"])
        if by.startswith("mattermost:"):
            title = f"{by.split(':', 1)[1]} asked: {title.removeprefix('You asked: ')}"
        await self.bus.publish_json(
            ALERTS,
            "jarvis.answer",
            {
                "severity": "important"
                if t["origin"] == "schedule" or kind.startswith(("position_", "pos_"))
                else "info",
                "agent": f"jarvis:answer:{tid}",
                "title": f"JARVIS · {title}",
                "note": t["answer"],
                "task": tid,
                # one message per event: the alert agent puts this view in the held alert
                **({"for_alert": alert_id} if alert_id else {}),
            },
        )
        return True

    async def cycle(self) -> None:
        msgs = await self.bus.read_group(GROUP, AGENT, [ALERTS], count=50, block_ms=self.block_ms)
        for stream, entry_id, kind, data in msgs:
            try:
                await self.on_event(kind, data, entry_id)
            except Exception:
                log.exception("jarvis event failed")
            await self.bus.ack(stream, GROUP, entry_id)
        await self.schedules()
        try:
            await self.train_brain()
        except Exception:
            log.exception("jarvis training failed")
        await self.watch_charts()
        try:
            await self.keep_book()
        except Exception:
            log.exception("jarvis book failed")
        try:
            await self.keep_lab()
        except Exception:
            log.exception("jarvis lab failed")
        try:
            await self.keep_research()
        except Exception:
            log.exception("jarvis research failed")
        try:
            await self.keep_desk()
        except Exception:
            log.exception("idea desk failed")
        tid = await E.next_task(self.pool)
        if tid is None:
            return
        if not self.on:
            await E.step(self.pool, tid, "error", "Jarvis is off (no ANTHROPIC_API_KEY)")
            await self.pool.execute(
                "UPDATE jarvis_tasks SET status = 'failed', error = 'Jarvis is off',"
                " finished_at = now() WHERE id = $1",
                tid,
            )
            await self.post(tid)  # passes a held alert back
            return
        self.stats["tasks"] += 1
        try:
            await self.thinker.work(tid)
            await book.save_verdict(self.pool, tid)
            await book.save_debate(self.pool, tid)
        except Exception as e:  # never leave a task "running" or an alert held for ever
            log.exception("jarvis task failed", extra={"task": tid})
            await self.pool.execute(
                "UPDATE jarvis_tasks SET status = 'failed', error = $2, finished_at = now()"
                " WHERE id = $1 AND status IN ('queued', 'running')",
                tid, f"{type(e).__name__}: {e}"[:500],
            )  # fmt: skip
        await self.post(tid)

    async def run(self) -> None:
        if not self.on:
            log.warning("Jarvis is off (no ANTHROPIC_API_KEY or JARVIS_ENABLED=0)")
        await self.bus.ensure_group(ALERTS, GROUP)
        await E.recover(self.pool)
        await self.pool.execute(  # a run cut off by a restart is not resumed
            "UPDATE jarvis_backtests SET status = 'failed', finished_at = now(),"
            " error = 'interrupted by a restart: ask again' WHERE status = 'running'"
        )
        while not self._stop:
            try:
                await self.cycle()
            except Exception:
                self.stats["errors"] = self.stats.get("errors", 0) + 1
                log.exception("jarvis cycle failed")
                await asyncio.sleep(2)
            await self._beat()

    def stop(self) -> None:
        self._stop = True

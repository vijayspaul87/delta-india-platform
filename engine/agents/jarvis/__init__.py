"""Jarvis agent: watches the ALERTS stream, turns events into thoughts, works them one at a time.

- Reads ALERTS with its own consumer group; triggers.match decides (no AI) whether an event is
  worth a thought; a cooldown per trigger name (JARVIS_COOLDOWN_MIN) and the daily budget
  (JARVIS_DAILY_USD) keep it cheap. Skipped triggers are logged as 'skip' steps.
- Owner questions (POST /jarvis/ask) are queued tasks too and go first.
- One task at a time (engine.Thinker); a restart resumes running tasks (engine.recover).
- Heartbeat `health:jarvis` carries what it is doing now, for the page's core.

No Delta keys. Its tools take risk away or only read (engine/jarvis/tools.py).
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from engine.common.bus import RedisBus
from engine.common.config import Settings
from engine.common.trading.streams import ALERTS
from engine.jarvis import engine as E
from engine.jarvis import triggers

log = logging.getLogger("jarvis")
AGENT = "jarvis"
GROUP = "jarvis"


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

    @property
    def on(self) -> bool:
        return self.s.jarvis_enabled and bool(self.s.anthropic_api_key or self.client)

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

    async def on_event(self, kind: str, data: dict[str, Any]) -> int | None:
        """Maybe queue a task for one alert. Returns the task id, or None."""
        self.stats["events"] += 1
        t = triggers.match(kind, data)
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
            model=model, detail={"alert": kind},
        )  # fmt: skip

    async def cycle(self) -> None:
        msgs = await self.bus.read_group(GROUP, AGENT, [ALERTS], count=50, block_ms=self.block_ms)
        for stream, entry_id, kind, data in msgs:
            try:
                await self.on_event(kind, data)
            except Exception:
                log.exception("jarvis event failed")
            await self.bus.ack(stream, GROUP, entry_id)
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
            return
        self.stats["tasks"] += 1
        await self.thinker.work(tid)

    async def run(self) -> None:
        if not self.on:
            log.warning("Jarvis is off (no ANTHROPIC_API_KEY or JARVIS_ENABLED=0)")
        await self.bus.ensure_group(ALERTS, GROUP)
        await E.recover(self.pool)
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

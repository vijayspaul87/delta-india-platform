"""Setups agent: posts short-term entry setups (engine/analysis/entry.py) to Mattermost.

Read-only: it never places orders. Each tradable setup (long or short, only with the 1h / 4h
trend) goes to the ALERTS stream with signed Place order / Skip buttons; pressing Place order
asks for the authenticator code in Mattermost and only then does the API submit the order
(Risk -> Execution). At most SETUPS_PER_HOUR posts, one per symbol and side per 20 minutes.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from engine.agents.setups.bot import Bot
from engine.agents.setups.monitor import TradeMonitor
from engine.analysis.entry import VALID_S, Setup, load_params, load_setup
from engine.common.bus import RedisBus
from engine.common.mmactions import action_key, button, sign
from engine.common.trading.limits import live_environment
from engine.common.trading.streams import ALERTS

log = logging.getLogger("setups")
AGENT = "setups"
SAME_SIDE_S = 20 * 60


async def setup_buttons(bus: RedisBus, s: Setup, action_url: str) -> list[dict[str, Any]]:
    key = await action_key(bus)
    d = s.to_dict()
    return [
        button("Place order", action_url, sign(key, {"a": "place", "setup": d}, VALID_S), "good"),
        button("Skip", action_url, sign(key, {"a": "skip", "id": d["id"]}, VALID_S)),
    ]


@dataclass
class SetupsAgent:
    pool: Any
    bus: RedisBus
    symbols: list[str]
    action_url: str
    per_hour: int = 4
    every_s: float = 60
    stats: dict[str, Any] = field(
        default_factory=lambda: {
            "cycles": 0,
            "posted": 0,
            "ready": 0,
            "wait": 0,
            "no_trade": 0,
            "skip": 0,
            "errors": 0,
        }
    )
    _posted: list[float] = field(default_factory=list)
    _last: dict[str, float] = field(default_factory=dict)
    _stop: bool = False
    bot: Bot | None = None
    monitor: TradeMonitor | None = None

    async def check(self, symbol: str) -> Setup | None:
        s, size = await load_setup(self.pool, symbol)
        self.stats[s.status] = self.stats.get(s.status, 0) + 1
        bot_note = None
        if self.bot is not None:
            if await self.bot.consider(s):
                self.stats["bot_taken"] = self.stats.get("bot_taken", 0) + 1
                return s  # the bot took it: its own message replaces the setup card
            mode = self.bot.last_mode.upper()
            bot_note = (
                f"{mode}: skipped: {self.bot.last_skip}"
                if self.bot.last_mode != "off"
                else f"OFF: {self.bot.last_skip}"
            )
        if not s.tradable:
            return None
        now = time.time()
        self._posted = [t for t in self._posted if now - t < 3600]
        side_key = f"{symbol}:{s.side}"
        if len(self._posted) >= self.per_hour or now - self._last.get(side_key, 0) < SAME_SIDE_S:
            return None
        self._posted.append(now)
        self._last[side_key] = now
        self.stats["posted"] += 1
        await self.bus.publish_json(
            ALERTS,
            "setup",
            {
                "severity": "info",
                "agent": f"setup:{s.id}",
                "title": f"{s.status.upper()} {'long' if s.side == 'buy' else 'short'} {symbol}",
                "setup": s.to_dict(),
                "size": size,
                "live": live_environment(),
                "bot_note": bot_note,
                "mm_actions": await setup_buttons(self.bus, s, self.action_url),
            },
        )
        return s

    async def run(self) -> None:
        while not self._stop:
            self.stats["cycles"] += 1
            if self.bot is not None:
                try:
                    for c in await self.bot.manage():
                        self.stats["bot_closed"] = self.stats.get("bot_closed", 0) + 1
                        log.info("bot trade closed", extra=c)
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("bot manage failed")
            if self.monitor is not None:
                try:
                    await self.monitor.check()
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("trade monitor failed")
            try:
                chosen = (await load_params(self.pool)).symbols
            except Exception:
                chosen = []
            for sym in [x for x in self.symbols if not chosen or x in chosen]:
                try:
                    await self.check(sym)
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("setup check failed", extra={"symbol": sym})
            await self.bus.heartbeat(
                AGENT,
                {"agent": AGENT, "ts": time.time(), **self.stats},
                ttl_s=int(self.every_s * 3),
            )
            await asyncio.sleep(self.every_s)

    def stop(self) -> None:
        self._stop = True

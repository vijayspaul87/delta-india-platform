"""Run the news agent:  python -m engine.agents.news  (no keys; public RSS feeds only)."""

from __future__ import annotations

import asyncio
import signal

import httpx

from engine.agents.news import DEFAULT_FEEDS, NewsAgent, parse_feeds
from engine.agents.news.calendar import Calendar
from engine.common.bus import RedisBus
from engine.common.config import AgentRole, get_settings
from engine.common.db import connect_pool, migrate
from engine.common.logging import setup_logging


async def main() -> None:
    s = get_settings().model_copy(update={"agent_role": AgentRole.NEWS})
    setup_logging(s.log_level, s.log_format)
    pool = await connect_pool(s.postgres_dsn, max_size=2)
    await migrate(pool)
    bus = RedisBus.from_url(s.redis_url)
    async with httpx.AsyncClient(timeout=15, follow_redirects=True) as http:
        agent = NewsAgent(
            pool,
            bus,
            http,
            parse_feeds(s.news_feeds or DEFAULT_FEEDS),
            poll_s=s.news_poll_s,
            alert_max_per_hour=s.news_alerts_per_hour,
            critical_score=s.news_critical_score,
            calendar=Calendar(
                pool,
                bus,
                http,
                url=s.econ_calendar_url,
                btc_move_pct=s.btc_move_pct,
                btc_window_min=s.btc_move_minutes,
            ),
        )
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, agent.stop)
        try:
            await agent.run()
        finally:
            await bus.aclose()
            await pool.close()


if __name__ == "__main__":
    asyncio.run(main())

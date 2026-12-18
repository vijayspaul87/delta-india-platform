"""Run the reviewer agent:  python -m engine.agents.reviewer  (AI trade reviews; no keys)."""

from __future__ import annotations

import asyncio
import signal

from engine.agents.reviewer import ReviewerAgent
from engine.common.bus import RedisBus
from engine.common.config import AgentRole, get_settings
from engine.common.db import connect_pool
from engine.common.logging import setup_logging


async def main() -> None:
    s = get_settings().model_copy(update={"agent_role": AgentRole.REVIEWER})
    setup_logging(s.log_level, s.log_format)
    pool = await connect_pool(s.postgres_dsn, max_size=2)
    bus = RedisBus.from_url(s.redis_url)
    agent = ReviewerAgent(s, pool, bus)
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

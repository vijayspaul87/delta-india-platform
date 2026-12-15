"""Run the strategy runner:  python -m engine.agents.strategy_runner  (no Delta keys)"""

from __future__ import annotations

import asyncio
import signal

from engine.agents.strategy_runner.agent import StrategyRunner
from engine.common.bus import RedisBus
from engine.common.config import AgentRole, get_settings
from engine.common.db import connect_pool, migrate
from engine.common.logging import setup_logging


async def main() -> None:
    settings = get_settings().model_copy(update={"agent_role": AgentRole.STRATEGY_RUNNER})
    setup_logging(settings.log_level, settings.log_format)
    pool = await connect_pool(settings.postgres_dsn)
    await migrate(pool)
    bus = RedisBus.from_url(settings.redis_url)
    agent = StrategyRunner(
        pool,
        bus,
        symbols=settings.trade_symbol_list,
        paper_contracts=settings.paper_contracts,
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
    try:
        import uvloop

        uvloop.run(main())
    except ImportError:
        asyncio.run(main())

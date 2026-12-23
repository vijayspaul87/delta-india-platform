"""Run the setups agent:  python -m engine.agents.setups  (no keys; never places orders)."""

from __future__ import annotations

import asyncio
import signal

from engine.agents.setups import SetupsAgent
from engine.agents.setups.bot import Bot
from engine.agents.setups.monitor import TradeMonitor
from engine.common.bus import RedisBus
from engine.common.config import AgentRole, get_settings
from engine.common.db import connect_pool
from engine.common.logging import setup_logging


async def main() -> None:
    s = get_settings().model_copy(update={"agent_role": AgentRole.SETUPS})
    setup_logging(s.log_level, s.log_format)
    pool = await connect_pool(s.postgres_dsn, max_size=2)
    bus = RedisBus.from_url(s.redis_url)
    agent = SetupsAgent(
        pool,
        bus,
        s.md_symbol_list,
        f"{s.api_internal_url}/integrations/mattermost/action",
        per_hour=s.setups_per_hour,  # 0 = no setup posts (the bot still runs)
        bot=Bot(pool, bus, s.trade_symbol_list, s.paper_contracts),
        ob_symbols=s.signal_symbol_list,  # every symbol alike (the bot: trade_symbols)
        ob_minutes=s.ob_signal_minutes,
    )
    if s.watch_enabled:
        agent.monitor = TradeMonitor(
            pool, bus, agent.action_url, status_min=s.watch_status_min, env=s.delta_env.value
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

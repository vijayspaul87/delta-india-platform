"""Run the Execution agent:  python -m engine.agents.execution

The only process that loads the trade key (AGENT_ROLE=execution is enforced by
load_delta_credentials). Testnet only until Phase 6 sign-off.
"""

from __future__ import annotations

import asyncio
import signal

from engine.agents.execution.agent import ExecutionAgent
from engine.common.bus import RedisBus
from engine.common.config import AgentRole, get_settings
from engine.common.db import connect_pool, migrate
from engine.common.delta.client import DeltaClient
from engine.common.logging import setup_logging
from engine.common.secrets import KeyKind, load_delta_credentials


async def main() -> None:
    settings = get_settings().model_copy(update={"agent_role": AgentRole.EXECUTION})
    setup_logging(settings.log_level, settings.log_format)
    creds = load_delta_credentials(settings, KeyKind.TRADE)
    pool = await connect_pool(settings.postgres_dsn)
    await migrate(pool)
    bus = RedisBus.from_url(settings.redis_url)
    async with DeltaClient.from_settings(settings, creds) as rest:
        agent = ExecutionAgent(
            pool,
            bus,
            rest,
            heartbeat_id=f"delta-india-exec-{settings.delta_env.value}",
            heartbeat_ttl_ms=settings.exec_heartbeat_ttl_ms,
            local_deadman_s=settings.exec_local_deadman_s,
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

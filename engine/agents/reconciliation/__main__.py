"""Run the Reconciliation agent:  python -m engine.agents.reconciliation  (read key only)"""

from __future__ import annotations

import asyncio
import signal

from engine.agents.reconciliation.agent import ReconciliationAgent
from engine.common.bus import RedisBus
from engine.common.config import AgentRole, get_settings
from engine.common.db import connect_pool, migrate
from engine.common.delta.client import DeltaClient
from engine.common.logging import setup_logging
from engine.common.secrets import KeyKind, load_delta_credentials


async def main() -> None:
    settings = get_settings().model_copy(update={"agent_role": AgentRole.RECONCILIATION})
    setup_logging(settings.log_level, settings.log_format)
    creds = load_delta_credentials(settings, KeyKind.READ)
    pool = await connect_pool(settings.postgres_dsn)
    await migrate(pool)
    bus = RedisBus.from_url(settings.redis_url)
    async with DeltaClient.from_settings(settings, creds) as rest:
        agent = ReconciliationAgent(
            pool,
            bus,
            rest,
            interval_s=settings.recon_interval_s,
            alert_after=settings.recon_mismatch_alert_after,
            kill_after=settings.recon_mismatch_kill_after,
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

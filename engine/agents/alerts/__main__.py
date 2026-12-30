"""Run the Alert agent:  python -m engine.agents.alerts  (no Delta keys)"""

from __future__ import annotations

import asyncio
import signal

import httpx

from engine.agents.alerts.agent import AlertAgent
from engine.agents.alerts.channels import Healthchecks, Mattermost, Ntfy, WebPush
from engine.common import claudecli
from engine.common.bus import RedisBus
from engine.common.config import AgentRole, get_settings
from engine.common.db import connect_pool, migrate
from engine.common.logging import register_secret, setup_logging


async def main() -> None:
    s = get_settings().model_copy(update={"agent_role": AgentRole.ALERTS})
    setup_logging(s.log_level, s.log_format)
    for secret in (s.mattermost_webhook_url, s.ntfy_topic, s.ntfy_token,
                   s.vapid_private_key, s.healthchecks_url):  # fmt: skip
        if secret:
            register_secret(secret)
    pool = await connect_pool(s.postgres_dsn)
    await migrate(pool)
    bus = RedisBus.from_url(s.redis_url)
    async with httpx.AsyncClient(timeout=10) as http:
        agent = AlertAgent(
            pool,
            bus,
            mattermost=Mattermost(s, http, bus),
            webpush=WebPush(s, pool),
            ntfy=Ntfy(s, http),
            healthchecks=Healthchecks(s, http),
            agent_down_s=s.alert_agent_down_s,
            daily_summary_utc=s.alert_daily_summary_utc,
            weekly_report_day=s.alert_weekly_report_day,
            # Jarvis comments on some alerts: wait for its view only while it is on
            jarvis_wait_s=s.alert_jarvis_wait_s if s.jarvis_enabled and claudecli.ai_on(s) else 0,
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

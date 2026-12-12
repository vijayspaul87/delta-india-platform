"""Run the Market Data agent:  python -m engine.agents.market_data"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal

from engine.agents.market_data.agent import MarketDataAgent, MarketDataConfig
from engine.common.bus import RedisBus
from engine.common.config import AgentRole, get_settings
from engine.common.db import connect_pool, migrate
from engine.common.delta.client import DeltaClient
from engine.common.logging import setup_logging
from engine.common.marketdata.store import MarketDataStore
from engine.common.secrets import KeyKind, MissingSecretError, load_delta_credentials


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level, settings.log_format)
    if settings.agent_role is not AgentRole.MARKET_DATA:
        settings = settings.model_copy(update={"agent_role": AgentRole.MARKET_DATA})

    creds = None
    if settings.md_private_feed:
        with contextlib.suppress(MissingSecretError):
            creds = load_delta_credentials(settings, KeyKind.READ)

    if settings.md_resolution_rejected:
        logging.getLogger(__name__).error(
            "MD_CANDLE_RESOLUTIONS: Delta does not offer these, ignored",
            extra={"ignored": settings.md_resolution_rejected},
        )
    pool = await connect_pool(settings.postgres_dsn)
    await migrate(pool)
    bus = RedisBus.from_url(settings.redis_url)
    cfg = MarketDataConfig(
        public_ws_url=settings.delta_ws_public_url,
        private_ws_url=settings.delta_ws_private_url,
        symbols=settings.md_symbol_list,
        resolutions=settings.md_resolution_list,
        mark_candles=settings.md_mark_candles,
        book_snapshot_interval_s=settings.md_book_snapshot_interval_s,
        book_snapshot_depth=settings.md_book_snapshot_depth,
        candle_verify_interval_s=settings.md_candle_verify_interval_s,
        backfill_on_start_hours=settings.md_backfill_on_start_hours,
        ws_kwargs={"user_agent": settings.user_agent},
    )
    async with DeltaClient.from_settings(settings, creds) as rest:
        agent = MarketDataAgent(
            cfg, rest=rest, store=MarketDataStore(pool), bus=bus, credentials=creds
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

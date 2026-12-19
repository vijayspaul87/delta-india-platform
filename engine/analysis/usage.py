"""The AI bill outside Jarvis's tasks: one ai_usage row per call (purpose, model, cost)."""

from __future__ import annotations

import logging
from decimal import Decimal
from typing import Any

log = logging.getLogger(__name__)


async def record(pool: Any, purpose: str, model: str, usage: Any) -> None:
    """Store one call's cost. Never raises: a bookkeeping problem must not lose the answer."""
    if pool is None or usage is None:
        return
    try:
        from engine.jarvis.engine import cost  # one price table for all AI calls

        def g(name: str) -> int:
            return int(getattr(usage, name, 0) or 0)

        await pool.execute(
            "INSERT INTO ai_usage (purpose, model, input_tokens, output_tokens, cost_usd)"
            " VALUES ($1, $2, $3, $4, $5)",
            purpose,
            model,
            g("input_tokens") + g("cache_read_input_tokens") + g("cache_creation_input_tokens"),
            g("output_tokens"),
            Decimal(str(round(cost(model, usage), 6))),
        )
    except Exception:
        log.warning("ai usage not recorded (%s)", purpose, exc_info=True)

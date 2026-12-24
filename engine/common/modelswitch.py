"""When a Claude model is gone (retired, renamed, not offered to this account), send the same
request to the next model of the chain (engine/common/models.py) and note the switch in
`model_switches`. Only for that error: rate limits, bad requests, refusals, network trouble and
every other failure go to the caller unchanged. The settings are never changed here: the next
request tries the owner's model first again.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

import anthropic

from engine.common import models
from engine.common.claudecli import ModelGoneError

log = logging.getLogger(__name__)


def is_gone(e: Exception) -> bool:
    """The model does not exist for us. The API says 404 `not_found_error` (a 404 without that
    type comes from something in between, e.g. a proxy); `claude -p` has its own error."""
    if isinstance(e, ModelGoneError):
        return True
    return isinstance(e, anthropic.NotFoundError) and e.type == "not_found_error"


async def send[R](
    model: str, call: Callable[[str], Awaitable[R]], *, task: str, pool: Any = None
) -> tuple[R, str]:
    """`await call(model)`, moving down the chain while the model is gone. Returns (the result,
    the model that gave it); raises the first error when no model of the chain is there."""
    try:
        return await call(model), model
    except Exception as e:
        if not is_gone(e):
            raise
        first = e
    log.warning("%s: %s is not available (%s)", task, model, first)
    for m in models.fallbacks(model):
        try:
            r = await call(m)
        except Exception as e:
            if not is_gone(e):
                raise
            log.warning("%s: %s is not available either (%s)", task, m, e)
            continue
        log.warning("%s: switched from %s to %s", task, model, m)
        await record(pool, task, model, m, str(first))
        return r, m
    raise first


async def record(pool: Any, task: str, from_model: str, to_model: str, reason: str) -> None:
    """One row per task and pair of models a day (a gone model fails on every call). Never
    raises: a bookkeeping problem must not lose the answer."""
    if pool is None:
        return
    try:
        await pool.execute(
            "INSERT INTO model_switches (task, from_model, to_model, reason)"
            " SELECT $1, $2, $3, $4 WHERE NOT EXISTS (SELECT 1 FROM model_switches"
            " WHERE task = $1 AND from_model = $2 AND to_model = $3"
            " AND ts > now() - interval '1 day')",
            task,
            from_model,
            to_model,
            reason[:300],
        )
    except Exception:
        log.warning("model switch not recorded (%s)", task, exc_info=True)


async def recent(pool: Any, days: int = 30, limit: int = 20) -> list[dict[str, Any]]:
    rows = await pool.fetch(
        "SELECT ts, task, from_model, to_model, reason FROM model_switches"
        " WHERE ts > now() - make_interval(days => $1) ORDER BY ts DESC LIMIT $2",
        days,
        limit,
    )
    return [dict(r) for r in rows]


async def announce(pool: Any, bus: Any) -> int:
    """Alert the owner once for each switch to a smaller model that is not yet announced.
    Returns how many were announced. Never raises."""
    from engine.common.trading.streams import ALERTS

    try:
        rows = await pool.fetch(
            "UPDATE model_switches SET alerted = true WHERE NOT alerted"
            " RETURNING task, from_model, to_model, reason, ts"
        )
        for r in rows:
            await bus.publish_json(
                ALERTS,
                "model.switch",
                {
                    "severity": "warn",
                    "agent": f"model:{r['task']}",
                    "id": f"model:{r['task']}:{r['ts'].isoformat()}",
                    "title": f"⚠️ Claude switched to a smaller model · {r['task']}",
                    "reason": (
                        f"{r['from_model']} is not available, so {r['to_model']} answered."
                        " Answers may be less careful until the owner's model is back."
                    ),
                },
            )
        return len(rows)
    except Exception:
        log.warning("model switch alerts failed", exc_info=True)
        return 0

"""Kill switch state. Activating it never requires step-up auth (PLAN.md §8).

While active, Risk rejects everything except cancels and reduce-only closes, and Execution
cancels all orders and flattens positions.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import asyncpg

from engine.common.trading.audit import audit


@dataclass(frozen=True, slots=True)
class KillState:
    active: bool
    reason: str | None
    changed_by: str
    changed_at: datetime
    flatten_wanted: bool = False  # a flatten was asked for and is not finished yet


async def get_kill_state(pool: asyncpg.Pool | asyncpg.Connection) -> KillState:
    r = await pool.fetchrow(
        "SELECT active, reason, changed_by, changed_at, flatten_wanted FROM kill_switch"
        " WHERE id = 1"
    )
    assert r is not None, "kill_switch row missing (migration 0002 not applied?)"
    return KillState(
        r["active"], r["reason"], r["changed_by"], r["changed_at"], r["flatten_wanted"]
    )


async def set_kill_state(
    pool: asyncpg.Pool,
    active: bool,
    *,
    actor: str,
    reason: str | None = None,
    flatten: bool = False,
) -> KillState:
    """`flatten`: also ask Execution to cancel all orders and close all positions. The mark
    stays until Execution reports flat (it polls it: the bus message is only the fast path).
    Without it only new risk is blocked. Turning the switch on again never drops a mark that
    is still waiting; releasing clears it."""
    async with pool.acquire() as conn, conn.transaction():
        before = await get_kill_state(conn)
        await conn.execute(
            "UPDATE kill_switch SET active = $1, reason = $2, changed_by = $3, changed_at = now(),"
            " flatten_wanted = $1 AND ($4 OR flatten_wanted) WHERE id = 1",
            active,
            reason,
            actor,
            flatten,
        )
        after = await get_kill_state(conn)
        await audit(
            conn,
            actor,
            "kill_switch.activate" if active else "kill_switch.release",
            "kill_switch",
            before={"active": before.active, "reason": before.reason},
            after={"active": after.active, "reason": after.reason},
        )
    return after


async def flatten_done(pool: asyncpg.Pool) -> None:
    """Execution: the account is flat, the asked-for flatten is finished."""
    await pool.execute("UPDATE kill_switch SET flatten_wanted = FALSE WHERE id = 1")

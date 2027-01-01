"""Undo a change Jarvis made, and the owner's answers to its proposals (docs/JARVIS.md §3).

An undo puts back the values from before, only if nothing has changed them since (otherwise
it says so and changes nothing). Undoing something that would add risk to a LIVE book (back to
live, a higher live value) needs the owner's step-up: `adds_risk` names it, the API checks.
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any


def _load(v: Any) -> dict[str, Any]:
    return json.loads(v) if isinstance(v, str) else dict(v or {})


def same(cur: Any, v: Any) -> bool:
    """Is the DB value `cur` still the recorded value `v` (JSON: numbers as strings, ISO)?"""
    if cur is None or v is None:
        return cur is None and v is None
    if isinstance(cur, bool) or isinstance(v, bool):
        return cur is v
    if hasattr(cur, "isoformat"):
        return bool(str(cur.isoformat()) == str(v))
    if isinstance(cur, str):
        return bool(cur == v)
    try:
        return bool(Decimal(str(cur)) == Decimal(str(v)))
    except InvalidOperation:
        return False


def _val(k: str, v: Any) -> Any:
    """The JSON value back as a DB value."""
    if v is None or isinstance(v, bool) or k == "mode":
        return v
    if k == "side":
        return int(v)
    return Decimal(str(v))


async def adds_risk(pool: Any, ch: Any) -> str | None:
    """What an undo of `ch` would add to a live book (needs step-up), or None."""
    if ch["tool"] == "risk_limits":  # Jarvis only ever tightens: undoing it loosens
        return "loosening your guards back (" + ", ".join(_load(ch["before"])) + ")"
    if ch["tool"] == "pause_strategy":
        return f"resuming the {ch['symbol']} strategy"
    return None


async def undo(pool: Any, cid: int, actor: str) -> tuple[bool, str]:
    """(done, what happened)."""
    ch = await pool.fetchrow("SELECT * FROM jarvis_changes WHERE id = $1", cid)
    if ch is None:
        return False, "No such change."
    if ch["undone_at"] is not None:
        return False, f"Already undone by {ch['undone_by']}."
    before, after = _load(ch["before"]), _load(ch["after"])
    sym = ch["symbol"]
    if ch["tool"] in ("pause_autopilot", "book_settings", "hold_setup"):
        return False, "The autopilot was removed from the app: there is nothing to undo."
    if ch["tool"] == "pause_strategy" and "mode" in after:
        return False, "The pullback bot was removed from the app: there is nothing to undo."
    if ch["tool"] == "risk_limits":
        return await _undo_limits(pool, ch, cid, actor, before, after)
    elif ch["tool"] == "paper_undo":  # the tuner's paper settings again (paper only)
        from engine.analysis import papertuner

        ok, text = await papertuner.redo(pool, int(after["log_id"]), actor)
        return await _done(pool, ch, cid, actor) if ok else (ok, text)
    elif ch["tool"] == "pause_strategy":
        table, where, args, keys = "strategies", "name = $1", [sym], ["paused"]
    elif ch["tool"] == "doubt_alert_kind":  # back to trusted: its calls say BUY / SELL again
        table, where, args, keys = "alert_trust", "source = $1", [sym], ["trusted"]
    elif ch["tool"] == "alert_lesson":  # its calls say BUY / SELL again
        from engine.analysis import alertlearn

        if not await alertlearn.lesson_off(pool, int(sym)):
            return False, "That lesson is off already."
        return await _done(pool, ch, cid, actor)
    elif ch["tool"] == "pause_self_improvement":  # paper only: on again
        from engine.analysis import evolve

        if not await evolve.switch(pool, True, actor):
            return False, "Self-improvement is on already."
        return await _done(pool, ch, cid, actor)
    elif ch["tool"] == "strong_alerts_only":  # every idea goes to the phone again
        from engine.common import alertroute

        if not await alertroute.switch(pool, False, actor):
            return False, "Every trade idea is sent already."
        return await _done(pool, ch, cid, actor)
    elif ch["tool"] == "paper_quality_only":  # every paper bot may trade again
        from engine.analysis import paperquality

        if not await paperquality.switch(pool, False, actor):
            return False, "Every paper bot may trade already."
        return await _done(pool, ch, cid, actor)
    elif ch["tool"] == "position_plan":
        table, where, args = "position_plans", "symbol = $1", [sym]
        keys = ["side", "trail", "partial"]
    else:
        return False, f"{ch['tool']} cannot be undone."
    cur = await pool.fetchrow(f"SELECT * FROM {table} WHERE {where}", *args)  # noqa: S608
    if cur is None or not all(same(cur[k], after.get(k)) for k in keys):
        return False, "It was changed again since; nothing undone (change it by hand)."
    sets, vals = [], list(args)
    for k in keys:
        vals.append(_val(k, before.get(k)))
        sets.append(f"{k} = ${len(vals)}")
    extra = ""
    if table == "position_plans" and before.get("side") is None:  # there was no plan
        await pool.execute("DELETE FROM position_plans WHERE symbol = $1", sym)
        return await _done(pool, ch, cid, actor)
    if table in ("strategies", "alert_trust"):
        vals.append(actor)
        extra = f", updated_by = ${len(vals)}, updated_at = now()"
    await pool.execute(
        f"UPDATE {table} SET {', '.join(sets)}{extra} WHERE {where}",  # noqa: S608
        *vals,
    )
    return await _done(pool, ch, cid, actor)


async def _done(pool: Any, ch: Any, cid: int, actor: str) -> tuple[bool, str]:
    await pool.execute(
        "UPDATE jarvis_changes SET undone_at = now(), undone_by = $2 WHERE id = $1", cid, actor
    )
    return True, f"Undone: {ch['summary']}"


async def _undo_limits(
    pool: Any, ch: Any, cid: int, actor: str, before: dict[str, Any], after: dict[str, Any]
) -> tuple[bool, str]:
    """Global Risk limits Jarvis tightened: back to the values before, if still as it left them."""
    from engine.common.trading.limits import LimitStore

    store = LimitStore(pool)
    cur = (await store.load(None)).model_dump(mode="json")
    if any(cur.get(k) != v for k, v in after.items()):
        return False, "It was changed again since; nothing undone (change it by hand)."
    for k, v in before.items():
        await store.set(k, v, actor=actor)
    return await _done(pool, ch, cid, actor)

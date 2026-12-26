"""Undo a change Jarvis made, and the owner's answers to its proposals (docs/JARVIS.md §3).

An undo puts back the values from before, only if nothing has changed them since (otherwise
it says so and changes nothing). Undoing something that would add risk to a LIVE book (back to
live, a higher live value) needs the owner's step-up: `adds_risk` names it, the API checks.
"""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Any

BOOK_KEYS = ("risk_usd", "max_trades_day", "daily_loss_r", "mode", "paused_until", "pause_reason")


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
    if v is None or isinstance(v, bool) or k in ("mode", "pause_reason", "hold_reason"):
        return v
    if k == "side":
        return int(v)
    if k in ("paused_until", "hold_until"):
        from datetime import datetime

        return datetime.fromisoformat(v)
    if k == "max_trades_day":
        return int(v)
    return Decimal(str(v))


async def adds_risk(pool: Any, ch: Any) -> str | None:
    """What an undo of `ch` would add to a live book (needs step-up), or None."""
    if ch["tool"] == "risk_limits":  # Jarvis only ever tightens: undoing it loosens
        return "loosening your guards back (" + ", ".join(_load(ch["before"])) + ")"
    if ch["tool"] == "pause_strategy":
        if _load(ch["before"]).get("mode") == "paper":
            return None  # the pullback bot back to paper: no money at risk
        return f"resuming the {ch['symbol']} strategy"
    if ch["tool"] != "book_settings":
        return None
    before = _load(ch["before"])
    b = await pool.fetchrow("SELECT * FROM autopilot_books WHERE symbol = $1", ch["symbol"])
    if b is None:
        return None
    if before.get("mode") == "live":
        return f"putting the {ch['symbol']} autopilot back LIVE (real orders)"
    if b["mode"] == "live":
        for k in ("risk_usd", "max_trades_day", "daily_loss_r"):
            if k in before and Decimal(str(before[k])) > Decimal(str(b[k])):
                return f"raising the live {ch['symbol']} {k.replace('_', ' ')} back"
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
    if ch["tool"] in ("pause_autopilot", "book_settings"):
        table, where, args = "autopilot_books", "symbol = $1", [sym]
        keys = [k for k in after if k in BOOK_KEYS]
    elif ch["tool"] == "hold_setup":
        table, where = "autopilot_playbook", "symbol = $1 AND setup = $2"
        args = [sym, after.get("setup")]
        keys = ["hold_until", "hold_reason"]
    elif ch["tool"] == "risk_limits":
        return await _undo_limits(pool, ch, cid, actor, before, after)
    elif ch["tool"] == "paper_undo":  # the tuner's paper settings again (paper only)
        from engine.analysis import papertuner

        ok, text = await papertuner.redo(pool, int(after["log_id"]), actor)
        return await _done(pool, ch, cid, actor) if ok else (ok, text)
    elif ch["tool"] == "pause_strategy" and "mode" in after:  # the pullback bot (bot_config)
        table, where, args, keys = "bot_config", "id = $1", [1], ["mode"]
    elif ch["tool"] == "pause_strategy":
        table, where, args, keys = "strategies", "name = $1", [sym], ["paused"]
    elif ch["tool"] == "doubt_alert_kind":  # back to trusted: its calls say BUY / SELL again
        table, where, args, keys = "alert_trust", "source = $1", [sym], ["trusted"]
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
    if table in ("autopilot_books", "strategies", "alert_trust", "bot_config"):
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

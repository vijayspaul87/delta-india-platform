"""STRONG only alerts: which trade ideas leave the app (owner, 2026-12-31; table alert_route).

While it is on (the default), the phone and Mattermost get only the STRONG buys and sells and how
those ended. Every other trade idea (pullback setups, OB zones, confluence, Claude's signal, a
STRONG that says WAIT ...) is still made, graded and learned from as before; it just stays in the
app: Settings > Alerts and Bot > Ideas. Nothing else is touched: fills, stops, the kill switch,
position, risk, price, news and server alerts always go out. It places and changes no trade."""

from __future__ import annotations

from typing import Any

from engine.common import signaltext

STRONG = ("signal.strong", "signal.calm")
RESULT = "signal.result"
KEPT = {"app": "skipped: only STRONG alerts are sent"}  # alert_log.channels of a kept idea


def is_idea(kind: str) -> bool:
    return kind == "setup" or kind.startswith("signal.")


def name(kind: str) -> str:
    return "Pullback setups" if kind == "setup" else signaltext.STRATEGY.get(kind, kind)


async def enabled(pool: Any) -> bool:
    return bool(await pool.fetchval("SELECT strong_only FROM alert_route WHERE id = 1"))


async def kept(pool: Any, kind: str, payload: dict[str, Any]) -> bool:
    """Does this alert stay in the app? A result goes where its own alert went."""
    if not is_idea(kind):
        return False  # before any query: a database problem never holds a safety alert
    if kind in STRONG and signaltext.call(kind, payload) != "WAIT":
        return False
    if not await enabled(pool):
        return False
    if kind != RESULT:
        return True
    _, _, rest = str(payload.get("id") or "").partition(":")  # result:<kind>:<alert id>
    source, _, aid = rest.partition(":")
    return source not in STRONG or not await pool.fetchval(
        "SELECT 1 FROM alert_log WHERE kind = $1 AND payload->>'id' = $2"
        " AND NOT channels ? 'app' LIMIT 1",
        source, aid,
    )  # fmt: skip


async def switch(pool: Any, on: bool, actor: str) -> bool:
    """On or off; False when it was that already."""
    return bool(await pool.fetchval(
        "UPDATE alert_route SET strong_only = $1, changed_at = now(), changed_by = $2"
        " WHERE id = 1 AND strong_only <> $1 RETURNING 1",
        on, actor,
    ))  # fmt: skip


async def propose_off(pool: Any, bus: Any, why: str) -> int | None:
    """Jarvis's card: only the owner's approval sends every idea to the phone again."""
    from engine.analysis.tuneup import _propose

    return await _propose(pool, bus, "all_alerts", "alerts", {"strong_only": False},
                          "Send every trade idea to the phone again, not only STRONG",
                          why, why)  # fmt: skip


async def board(pool: Any) -> dict[str, Any]:
    """The switch, what it kept in the app in 7 days, and the last STRONG that was sent."""
    sw = await pool.fetchrow("SELECT * FROM alert_route WHERE id = 1")
    rows = await pool.fetch(
        "SELECT kind, count(*) AS n FROM alert_log WHERE channels ? 'app' AND kind <> $1"
        " AND ts > now() - interval '7 days' GROUP BY kind ORDER BY n DESC, kind",
        RESULT,
    )
    last = await pool.fetchrow(
        "SELECT ts, title FROM alert_log WHERE kind = ANY($1::text[]) AND NOT channels ? 'app'"
        " ORDER BY id DESC LIMIT 1",
        list(STRONG),
    )
    return {
        "strong_only": bool(sw["strong_only"]),
        "changed_at": sw["changed_at"].isoformat(),
        "changed_by": sw["changed_by"],
        "kept": [{"kind": r["kind"], "name": name(r["kind"]), "n": int(r["n"])} for r in rows],
        "last_strong": last and {"ts": last["ts"].isoformat(), "title": last["title"]},
    }


def text(b: dict[str, Any]) -> str:
    out = [
        "STRONG only alerts are ON: the phone and Mattermost get only STRONG buys and sells and"
        " how they ended. Other trade ideas stay in the app, and are still graded."
        if b["strong_only"]
        else "STRONG only alerts are OFF: every trade idea goes to Mattermost, and the important"
        " ones to the phone."
    ]
    if b["kept"]:
        out.append("Kept in the app in 7 days: "
                   + ", ".join(f"{k['name']} {k['n']}" for k in b["kept"]) + ".")  # fmt: skip
    last = b["last_strong"]
    out.append(f"Last STRONG sent: {last['title']} ({last['ts'][:16].replace('T', ' ')} UTC)."
               if last else "No STRONG alert was sent yet.")  # fmt: skip
    out.append("Fills, stops, kill switch, risk, price and news alerts always go out.")
    return "\n".join(out)

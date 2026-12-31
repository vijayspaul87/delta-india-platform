"""Only STRONG and PROBABLE alerts: which trade ideas leave the app (owner, 2026-12-31; table
alert_route).

While it is on (the default), the phone and Mattermost get only the STRONG (4h) and PROBABLE (30m
confluence at 8 of 8, or 7 of 8 with an OB idea or a retest) buys and sells, and how those ended.
Every other trade idea (pullback setups, OB zones, weaker confluence, Claude's signal, any WAIT) is
still made, graded and learned from as before; it just stays in the app: Settings > Alerts and
Bot > Ideas. So does a PROBABLE against a running STRONG trade: one direction at a time. A second
chance into a running STRONG is sent too, unless the owner is in that symbol already;
so is a confirmed STRONG (the paper test, confirm.py) and its end.
Nothing else is touched: fills, stops, the kill switch, position, risk, price, news
and server alerts always go out. It places and changes no trade."""

from __future__ import annotations

from typing import Any

from engine.common import signaltext

STRONG = ("signal.strong", "signal.calm", "signal.again", "signal.confirm")
RESULT = "signal.result"
KEPT = {"app": "skipped: only STRONG and PROBABLE are sent"}  # alert_log.channels of a kept idea


def kept_note(payload: dict[str, Any]) -> dict[str, str]:
    """Why it stayed in the app (alert_log.channels)."""
    mine = payload.get("in_trade")
    return {"app": f"skipped: {mine}"} if mine else dict(KEPT)


def is_idea(kind: str) -> bool:
    return kind == "setup" or kind.startswith("signal.")


def probable(kind: str, payload: dict[str, Any]) -> bool:
    """The best confluence ideas (agents/setups is_strong)."""
    return kind == "signal.confluence" and bool(payload.get("strong"))


def best(kind: str, payload: dict[str, Any]) -> bool:
    """A STRONG or PROBABLE buy or sell (not one that says WAIT)."""
    return (kind in STRONG or probable(kind, payload)) and signaltext.call(kind, payload) != "WAIT"


def name(kind: str) -> str:
    return "Pullback setups" if kind == "setup" else signaltext.STRATEGY.get(kind, kind)


async def against(pool: Any, payload: dict[str, Any]) -> bool:
    """A PROBABLE the other way round while a STRONG (4h) trade runs: one direction at a time."""
    from engine.analysis import strongsignals

    if not payload.get("symbol"):
        return False
    rows = await strongsignals.signals(pool, str(payload["symbol"]))
    going = [r["side"] for r in rows if r["status"] == "open"]
    return bool(going) and going[-1] != payload.get("side")


async def enabled(pool: Any) -> bool:
    return bool(await pool.fetchval("SELECT strong_only FROM alert_route WHERE id = 1"))


async def kept(pool: Any, kind: str, payload: dict[str, Any]) -> bool:
    """Does this alert stay in the app? A result goes where its own alert went."""
    if not is_idea(kind):
        return False  # before any query: a database problem never holds a safety alert
    if payload.get("in_trade"):  # a second chance, and the owner is in that symbol already
        return True
    top = best(kind, payload)
    if top and not (probable(kind, payload) and await against(pool, payload)):
        return False
    if not await enabled(pool):
        return False
    if kind != RESULT:
        return True
    _, _, rest = str(payload.get("id") or "").partition(":")  # result:<kind>:<alert id>
    source, _, aid = rest.partition(":")
    return not await pool.fetchval(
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
                          "Send every trade idea to the phone again, not only STRONG and PROBABLE",
                          why, why)  # fmt: skip


async def board(pool: Any) -> dict[str, Any]:
    """The switch, what it kept in the app in 7 days, and the last trade alert that was sent."""
    sw = await pool.fetchrow("SELECT * FROM alert_route WHERE id = 1")
    rows = await pool.fetch(
        "SELECT kind, count(*) AS n FROM alert_log WHERE channels ? 'app' AND kind <> $1"
        " AND ts > now() - interval '7 days' GROUP BY kind ORDER BY n DESC, kind",
        RESULT,
    )
    last = await pool.fetchrow(
        "SELECT ts, title FROM alert_log WHERE (kind = ANY($1::text[]) OR (kind ="
        " 'signal.confluence' AND payload->>'strong' = 'true')) AND NOT channels ? 'app'"
        " AND coalesce(channels->>'mattermost', '') <> 'merged' ORDER BY id DESC LIMIT 1",
        list(STRONG),
    )
    return {
        "strong_only": bool(sw["strong_only"]),
        "changed_at": sw["changed_at"].isoformat(),
        "changed_by": sw["changed_by"],
        "kept": [{"kind": r["kind"], "name": name(r["kind"]), "n": int(r["n"])} for r in rows],
        "last_sent": last and {"ts": last["ts"].isoformat(), "title": last["title"]},
    }


def text(b: dict[str, Any]) -> str:
    out = [
        "Only STRONG and PROBABLE alerts: ON. The phone and Mattermost get only those buys and"
        " sells and how they ended; a PROBABLE against a running STRONG trade stays in the app,"
        " so there is one direction at a time. Other trade ideas stay in the app"
        " and are still graded."
        if b["strong_only"]
        else "Only STRONG and PROBABLE alerts: OFF. Every trade idea goes to Mattermost,"
        " and the important ones to the phone."
    ]
    if b["kept"]:
        out.append("Kept in the app in 7 days: "
                   + ", ".join(f"{k['name']} {k['n']}" for k in b["kept"]) + ".")  # fmt: skip
    last = b["last_sent"]
    out.append(f"Last one sent: {last['title']} ({last['ts'][:16].replace('T', ' ')} UTC)."
               if last else "None was sent yet.")  # fmt: skip
    out.append("Fills, stops, kill switch, risk, price and news alerts always go out.")
    return "\n".join(out)

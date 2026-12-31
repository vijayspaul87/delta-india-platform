"""What an alert says in plain text: the strategy, BUY / SELL / WAIT, entry, stop and exit. The body
of the phone notice and of the alerts list in the app; the Mattermost card (mmformat.py) shows the
same strategy and call. `headline` is the title everywhere; `no_call` says so when an alert is
about the market but suggests no trade, so it is never read as a buy or a sell."""

from __future__ import annotations

from typing import Any

from engine.common.trading.livepnl import NAMES

STRATEGY = {
    "signal.ob": "OB zones (7m chart)",
    "signal.near": "OB zones, near miss (one rule failed)",
    "signal.reversal": "Trend reversal (30m)",
    "signal.retest": "Retest of a missed idea",
    "signal.zone": "Supply / demand zones (30m)",
    "signal.failed": "False break (30m)",
    "signal.confluence": "Confluence (30m)",
    "signal.frvp": "FRVP POC retest",
    "signal.claude": "Claude's signal",
    "signal.strong": "STRONG alerts (4h, trailing)",
    "signal.calm": "STRONG, calm month (4h, trailing)",
    "signal.again": "Second chance into a running STRONG (4h, trailing)",
    "signal.confirm": "Confirmation test (paper): STRONG, then the 7m candles agree",
}


# about the market, with no trade in it: what the alert is instead
NEWS = {
    "btc.move": "a price move",
    "chart.move": "a price move",
    "chart.level": "a price at a key level",
    "chart.regime": "a change in the market's mood",
    "price_alert": "the price you set",
    "econ.event": "a news event",
    "news.major": "news",
    "market.checkin": "Claude's view of the market",
    "strong.turned": "a turn of the 4h trend during a running trade",
    "strong.stop": "the stop of a running trade",
}
WEAK = ("signal.near", "signal.reversal")  # skipped by the strategy, or early: own risk
PLAIN = ("strong.turned", "strong.stop", "deadman.pause_failed")  # these bring their own words
ICON = {"BUY": "🟢", "SELL": "🔴", "WAIT": "🟡"}


def strategy(kind: str, p: dict[str, Any]) -> str:
    name = STRATEGY.get(kind, "")
    if kind == "signal.claude" and p.get("strategy"):
        return f"{name}, by {p['strategy']}"
    if kind == "signal.strong" and p.get("calm"):
        return f"{name} + calm month"
    return name


def call(kind: str, p: dict[str, Any]) -> str:
    """BUY / SELL / WAIT; a broken zone is news about a level, so it waits for the retest."""
    v = p.get("verdict")
    if isinstance(v, dict) and v.get("call"):
        return str(v["call"])
    return "WAIT" if kind == "signal.zone" else "BUY" if p.get("side") == "buy" else "SELL"


def no_target(entry: float, target: float) -> bool:
    """The target stored for a trade that has none (bot.far_target)."""
    return target >= entry * 5 or target <= entry / 5


def _num(v: Any) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _levels(entry: float | None, stop: float | None) -> list[str]:
    out = [f"Entry: {entry:,.1f}"] if entry else []
    if stop:
        away = f" ({abs(entry - stop):,.1f} points away)" if entry else ""
        out.append(f"Stop: {stop:,.1f}{away}")
    return out


def headline(kind: str, p: dict[str, Any]) -> str | None:
    """The title of a signal, the same on Mattermost, the phone and the app: '🟢 BUY BTC at 48,732.5
    · stop 48,572.0 · target 49,053.5'. None for every other alert (it keeps its own)."""
    s = p.get("setup")
    if kind == "setup" and isinstance(s, dict) and s.get("symbol"):
        name, side = (
            NAMES.get(s["symbol"], s["symbol"]),
            "BUY" if s.get("side") == "buy" else "SELL",
        )
        if s.get("status") == "ready":
            at = ""
            for word, key in (
                (" at", "entry"),
                (" · stop", "stop_loss"),
                (" · target", "take_profit"),
            ):
                v = _num(s.get(key))
                at += f"{word} {v:,.1f}" if v else ""
            return f"{ICON[side]} {side} {name}{at}"
        if s.get("status") == "wait":
            return f"{ICON['WAIT']} WAIT · {name}: {side} only when the trigger comes"
        return f"⚪ NO TRADE · {name}"
    if kind not in STRATEGY or not p.get("symbol"):
        return None
    do, name = call(kind, p), NAMES.get(p["symbol"], p["symbol"])
    if kind == "signal.zone":
        return f"{ICON['WAIT']} WAIT · {name}: a zone broke, no trade yet"
    if do == "WAIT":
        return (
            f"{ICON['WAIT']} WAIT · {name}: don't {'buy' if p.get('side') == 'buy' else 'sell'} yet"
        )
    # STRONG is only ever the 4h alert; the best 30m confluence ideas are PROBABLE
    grade = "STRONG " if kind in ("signal.strong", "signal.calm") else ""
    if kind == "signal.confluence" and p.get("strong"):
        grade = "PROBABLE "
    if kind == "signal.again":
        grade = "SECOND CHANCE "
    if kind == "signal.confirm":
        grade = "CONFIRMED "
    out = f"{ICON[do]} {grade}{do} {name}"
    out += " (weak idea)" if kind in WEAK else ""
    entry, stop, target = _num(p.get("entry")), _num(p.get("stop")), _num(p.get("target_2r"))
    if entry and target and no_target(entry, target):
        target = None
    out += f" at {entry:,.1f}" if entry else ""
    out += f" · stop {stop:,.1f}" if stop else ""
    out += f" · target {target:,.1f}" if target else ""
    return out + (" (paper test)" if kind == "signal.confirm" else "")


def no_call(kind: str) -> str | None:
    """'No buy or sell suggested' for an alert that is only about the market."""
    if kind == "signal.result":
        return "How an earlier alert ended. Not a new buy or sell."
    return f"No buy or sell suggested: this is only {NEWS[kind]}." if kind in NEWS else None


def signal(kind: str, p: dict[str, Any]) -> str:
    do, sym = call(kind, p), p.get("symbol", "")
    side = "BUY" if p.get("side") == "buy" else "SELL"
    v = p.get("verdict") if isinstance(p.get("verdict"), dict) else {}
    out = [f"{do} {sym} now" if do != "WAIT" else f"WAIT on {sym}, no trade yet"]
    out.append(f"Strategy: {strategy(kind, p)}")
    if kind == "signal.zone":
        return "\n".join([*out, f"Why: {p.get('why') or 'a zone was broken'}",
                          "Next: an alert follows if the retest holds"])  # fmt: skip
    if do == "WAIT":
        out.append(f"Why wait: {(v or {}).get('why') or 'the timeframes do not agree'}")
        out.append(f"If you still {side.lower()}:")
    out += _levels(_num(p.get("entry")), _num(p.get("stop")))
    t2, t4 = _num(p.get("target_2r")), _num(p.get("target_4r"))
    if t2 and no_target(_num(p.get("entry")) or t2, t2):
        t2 = None
    if p.get("exit_plan"):
        out.append(f"Exit: {p['exit_plan']}")
    elif t2:
        out.append(f"Exit: take profit at {t2:,.1f} (2R)"
                   + (f", then {t4:,.1f} (4R)" if t4 else ""))  # fmt: skip
    if p.get("already"):
        out.append(f"Already in: {p['already']}. Don't add to it for this.")
    if p.get("why") and do != "WAIT":
        out.append(f"Why: {p['why']}")
    if p.get("review"):
        out.append(f"Claude's review: {p['review']}")
    return "\n".join(out)


def bot(kind: str, p: dict[str, Any]) -> str:
    """A bot's trade opened or closed."""
    paper = str(p.get("mode") or "").lower() != "live"
    side = "BUY" if p.get("side") == "buy" else "SELL"
    entry = _num(p.get("entry"))
    out = [f"{'PAPER ' if paper else 'LIVE '}{side} {p.get('symbol', '')}"
           + (" (no real money)" if paper else ""), f"Strategy: {p['strategy_name']}"]  # fmt: skip
    if kind == "bot.close":
        x = _num(p.get("exit"))
        out += [f"Entry: {entry:,.1f}"] if entry else []
        out += [f"Exit: {x:,.1f} ({p.get('result', '')})"] if x else []
        out += [f"Result: {p['pnl']} USD after fees"] if p.get("pnl") is not None else []
        out += [str(p["note"])] if p.get("note") else []
        return "\n".join(out)
    out += _levels(entry, _num(p.get("stop_loss")))
    tp = _num(p.get("take_profit"))
    if tp and entry:
        out.append("Exit: no target, the stop follows the price" if no_target(entry, tp)
                   else f"Exit: take profit at {tp:,.1f}")  # fmt: skip
    return "\n".join([*out, *([f"Risk: {p['risk']}"] if p.get("risk") else [])])


def body(kind: str, p: dict[str, Any]) -> str | None:
    """The text for a signal or a bot's trade; None for every other alert."""
    if kind in STRATEGY and p.get("symbol"):
        return signal(kind, p)
    if kind in PLAIN and p.get("body"):
        return str(p["body"])
    if kind in ("bot.open", "bot.close") and p.get("strategy_name"):
        return bot(kind, p)
    return None

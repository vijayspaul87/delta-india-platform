"""Mattermost message layout: a coloured bar per message type, an icon, a short title and
tidy fields (Slack-compatible "attachments", which Mattermost renders). Mattermost has no
coloured text, so colour comes from the bar and green / red dots in the text.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from engine.common import signaltext
from engine.common.fx import inr

GREEN, RED, ORANGE, BLUE, GREY = "#2EA043", "#D93F3F", "#F0883E", "#3B82F6", "#8B949E"
TOPIC_COLOR = {"crypto": "#F7931A", "forex": "#8B5CF6", "world": "#64748B"}
SEVERITY_COLOR = {"critical": RED, "important": ORANGE, "info": BLUE}
ICON = {
    "summary.daily": ":bar_chart:",
    "summary.weekly": ":chart_with_upwards_trend:",
    "fill": ":white_check_mark:",
    "liquidation.fill": ":skull:",
    "position.opened": ":chart_with_upwards_trend:",
    "position.closed": ":checkered_flag:",
    "liquidation.risk": ":rotating_light:",
    "risk.rejected": ":no_entry:",
    "intent.failed": ":x:",
    "kill.manual": ":octagonal_sign:",
    "kill.auto": ":octagonal_sign:",
    "kill.executed": ":octagonal_sign:",
    "kill.released": ":large_green_circle:",
    "agent.down": ":red_circle:",
    "agent.recovered": ":large_green_circle:",
    "news.major": ":newspaper:",
    "econ.event": ":calendar:",
    "btc.move": ":zap:",
    "deploy.done": ":rocket:",
    "deploy.failed": ":boom:",
    "deploy.requested": ":package:",
    "backup.ok": ":floppy_disk:",
    "backup.failed": ":floppy_disk:",
    "monitor.firing": ":fire:",
    "monitor.resolved": ":ok:",
    "auth.new_device": ":key:",
    "setup.order": ":clipboard:",
    "guard.protect": ":shield:",
    "guard.position_risk": ":rotating_light:",
    "trail.move": ":arrow_heading_up:",
    "partial.take": ":moneybag:",
    "partial.skip": ":moneybag:",
    "edge.fading": ":chart_with_downwards_trend:",
    "bot.report": ":bar_chart:",
    "strategy.paused": ":octagonal_sign:",
    "signal.ob": ":dart:",
    "signal.near": ":warning:",
    "signal.reversal": ":arrows_counterclockwise:",
    "signal.claude": ":brain:",
    "signal.strong": ":zap:",
    "signal.calm": ":gem:",
    "signal.retest": ":rotating_light:",
    "signal.zone": ":construction:",
    "signal.failed": ":leftwards_arrow_with_hook:",
    "signal.confluence": ":dart:",
    "signal.frvp": ":bar_chart:",
    "signal.result": ":scales:",
    "verdict.morning": ":sunrise:",
    "bot.open": ":robot_face:",
    "bot.close": ":robot_face:",
    "watch.progress": ":eyes:",
    "watch.warn": ":eyes:",
    "watch.status": ":eyes:",
    "jarvis.act": ":robot_face:",
    "jarvis.answer": ":robot_face:",
    "jarvis.proposal": ":raised_hand:",
    "jarvis.backtest": ":test_tube:",
    "jarvis.research": ":microscope:",
    "jarvis.desk": ":bulb:",
    "jarvis.evolve": ":seedling:",
    "jarvis.code": ":hammer_and_wrench:",
    "watch.order": ":eyes:",
    "recon.mismatch": ":warning:",
    "test": ":bell:",
}
HIDE = {
    "pnl",  # shown once, formatted, as the PnL field
    "severity",
    "agent",
    "title",
    "link",
    "fills",
    "positions",
    "kill",
    "equity",
    "by",
    "mm_actions",
    "usd_inr",
}
FIELD = re.compile(r"^([A-Za-z][\w /.-]{0,30}):\s+(.+)$")


def num(v: Any) -> Decimal | None:
    try:
        return None if v is None or v == "" else Decimal(str(v))
    except (InvalidOperation, ValueError):
        return None


def dot(v: Decimal | None) -> str:
    return (
        ""
        if v is None
        else ":large_green_circle: "
        if v > 0
        else ":red_circle: "
        if v < 0
        else ":white_circle: "
    )


def money(v: Decimal | None, unit: str = "USD") -> str:
    return "—" if v is None else f"{v:+,.2f} {unit}"


# the guide's moves in words (Mattermost signal cards)
MOVES = {
    "reject": "tested and rejected",
    "break": "closed through",
    "reversal": "structure broke",
    "retest": "retest held",
    "failed": "level gave way",
}


WAIT_AMBER = "#f59e0b"


def color_for(kind: str, severity: str, payload: dict[str, Any]) -> str:
    if kind == "summary.daily":
        ch = num(payload.get("change_24h"))
        return GREY if not ch else GREEN if ch > 0 else RED
    if kind == "summary.weekly":
        net = num(payload.get("net")) if payload.get("trades") else num(payload.get("change_7d"))
        return GREY if not net else GREEN if net > 0 else RED
    if kind == "signal.result":
        return {"passed": GREEN, "failed": RED}.get(str(payload.get("result")), GREY)
    v = payload.get("verdict")
    if kind in ("signal.strong", "signal.calm"):
        return GREEN if payload.get("side") == "buy" else RED
    if kind.startswith("signal.") and isinstance(v, dict) and v.get("call"):
        # the clear call decides the colour: green BUY, red SELL, amber WAIT
        return {"BUY": GREEN, "SELL": RED}.get(v["call"], WAIT_AMBER)
    if kind in ("signal.ob", "signal.retest", "signal.failed", "signal.confluence", "signal.frvp"):
        return GREEN if payload.get("side") == "buy" else RED
    if kind == "signal.zone":
        return "#8b5cf6"  # violet: a zone flipped, wait for the retest
    if kind == "signal.near":
        return "#f59e0b"  # amber: a near miss, your call
    if kind == "signal.reversal":
        return "#2563eb"  # blue: a possible trend reversal
    if kind == "bot.report":
        rows = payload.get("rows") or []
        best = num(rows[0].get("total_r")) if rows else None
        return GREY if not best else GREEN if best > 0 else RED
    if kind == "btc.move":
        return GREEN if (num(payload.get("change_pct")) or 0) > 0 else RED
    if kind == "econ.event":
        return SEVERITY_COLOR.get("critical" if payload.get("stage") != "30m" else severity, GREY)
    if kind == "news.major":
        return TOPIC_COLOR.get(str(payload.get("topic")), GREY)
    if kind == "watch.progress":
        return GREEN
    if kind == "watch.status":
        pnl = num(payload.get("pnl"))
        return GREY if not pnl else GREEN if pnl > 0 else RED
    if kind == "bot.close":
        pnl = num(payload.get("pnl"))
        return GREY if not pnl else GREEN if pnl > 0 else RED
    if kind in ("fill", "position.opened", "bot.open"):
        side = str(payload.get("side") or "").lower()
        size = num(payload.get("size"))
        long = side == "buy" or (not side and size is not None and size > 0)
        return GREEN if long else RED
    if kind == "backup.ok" and severity == "info":
        return GREEN
    if kind in ("deploy.done", "monitor.resolved", "kill.released", "agent.recovered"):
        return GREEN
    if kind == "position.closed":
        pnl = num(payload.get("realized_pnl"))
        return GREY if not pnl else GREEN if pnl > 0 else RED
    return SEVERITY_COLOR.get(severity, GREY)


def _fields(body: str) -> tuple[list[dict[str, Any]], str]:
    """'key: value' lines -> short fields; other lines stay text."""
    fields, rest = [], []
    for line in body.splitlines():
        m = FIELD.match(line.strip())
        if m and m.group(1).lower() in HIDE:
            continue  # data for the card (title, buttons ...), not a line to show
        if m:
            fields.append(
                {
                    "short": True,
                    "title": m.group(1).replace("_", " ").capitalize(),
                    "value": m.group(2)[:300],
                }
            )
        elif line.strip():
            rest.append(line)
    return fields, "\n".join(rest)


def alert_message(
    severity: str, kind: str, title: str, body: str, payload: dict[str, Any]
) -> dict[str, Any]:
    if kind == "setup" and isinstance(payload.get("setup"), dict):
        return setup_message(
            payload["setup"],
            payload.get("mm_actions"),
            payload.get("size"),
            live=payload.get("live"),
        )
    icon = ICON.get(kind.split(":")[0], ":information_source:")
    color = color_for(kind, severity, payload)
    att: dict[str, Any] = {"fallback": f"{title}\n{body}"[:1000], "color": color}
    rate = num(payload.get("usd_inr"))

    def rupees(v: Decimal | None, signed: bool = False) -> str:
        r = inr(v, rate, signed=signed)
        return f"\n{r}" if r else ""

    if kind == "summary.daily":
        ch = num(payload.get("change_24h"))
        eq = num(payload.get("equity"))
        fills = payload.get("fills") or {}
        pos = payload.get("positions") or {}
        att["title"] = f"{icon} Daily summary  {dot(ch)}{money(ch)}"
        att["fields"] = [
            {
                "short": True,
                "title": "Equity",
                "value": f"{eq:,.2f} USD{rupees(eq)}" if eq is not None else "—",
            },
            {
                "short": True,
                "title": "24h change",
                "value": f"{dot(ch)}{money(ch)}{rupees(ch, True)}",
            },
            {
                "short": True,
                "title": "Fills",
                "value": ", ".join(f"{k} {v}" for k, v in fills.items()) or "none",
            },
            {
                "short": True,
                "title": "Open positions",
                "value": ", ".join(f"{'🟢' if v > 0 else '🔴'} {k} {v:+d}" for k, v in pos.items())
                or "flat",
            },
        ]
        extra = [
            ln
            for ln in body.splitlines()
            if not ln.startswith(("Equity", "Fills", "Open positions"))
        ]
        if payload.get("kill"):
            extra.insert(0, ":octagonal_sign: **KILL SWITCH IS ON**")
        att["text"] = "\n".join(extra)
    elif kind == "summary.weekly":
        net = num(payload.get("net"))
        ch = num(payload.get("change_7d"))
        eq = num(payload.get("equity"))
        prev = num(payload.get("prev_net"))
        n = int(payload.get("trades") or 0)
        att["title"] = f"{icon} Weekly report  " + (
            f"{dot(net)}{money(net)}" if n else f"{dot(ch)}{money(ch)}"
        )
        att["fields"] = [
            {
                "short": True,
                "title": "Equity",
                "value": f"{eq:,.2f} USD{rupees(eq)}" if eq is not None else "—",
            },
            {
                "short": True,
                "title": "Week change",
                "value": f"{dot(ch)}{money(ch)}{rupees(ch, True)}",
            },
            {
                "short": True,
                "title": "Your trades",
                "value": f"{n} closed · win {payload.get('win_rate')}%" if n else "none closed",
            },
            {
                "short": True,
                "title": "Net (last week)",
                "value": (f"{dot(net)}{money(net)}{rupees(net, True)}" if n else "—")
                + (f" ({money(prev)})" if prev is not None else ""),
            },
        ]
        att["text"] = "\n".join(
            ln for ln in body.splitlines() if not ln.startswith(("Equity", "Your trades:"))
        )
    elif kind == "signal.result":
        att["title"] = title  # it starts with ✅ / ❌ / ⌛ already
        att["text"] = "\n".join(
            x
            for x in (
                f"**Why:** {payload.get('reason', '')}",
                f"**The alert:** {payload.get('alert_title')}"
                if payload.get("alert_title")
                else "",
                f":bar_chart: {payload.get('record')}" if payload.get("record") else "",
            )
            if x
        )
    elif kind in (
        "signal.ob",
        "signal.near",
        "signal.reversal",
        "signal.retest",
        "signal.zone",
        "signal.failed",
        "signal.confluence",
        "signal.frvp",
        "signal.claude",
        "signal.strong",
        "signal.calm",
    ):
        att["title"] = signaltext.headline(kind, payload) or f"{icon} {title}"
        e, sl = num(payload.get("entry")), num(payload.get("stop"))
        t2, t4 = num(payload.get("target_2r")), num(payload.get("target_4r"))
        tf = num(payload.get("trail_from"))
        do = signaltext.call(kind, payload)
        verb = "buy" if payload.get("side") == "buy" else "sell"
        doubt = (payload.get("verdict") or {}).get("why") or "the timeframes do not agree"
        if kind == "signal.zone":
            act = "nothing yet. Another alert follows if the retest holds."
        elif do == "WAIT":
            act = f"nothing yet, don't {verb}. Why: {doubt}."
        elif kind in signaltext.WEAK:
            act = f"a weak **{do}** idea at your own risk. Skip it unless your own view agrees."
        else:
            act = f"**{do} now** at the entry below, with its stop-loss. Your call: not placed."
        who = (f":point_right: **What to do:** {act}\n"
               f":label: **Strategy:** {signaltext.strategy(kind, payload)}")  # fmt: skip

        def pts(v: Decimal | None) -> str:
            return f"{v - e:+,.0f}".replace("-", "\u2212") if v is not None and e else ""

        va = payload.get("value_area") or {}
        rows = [
            "| | Price | From entry |",
            "|:---|---:|---:|",
            f"| :dart: **Entry** (limit) | **{e:,.1f}** | |" if e else "",
            f"| :octagonal_sign: **Stop-loss** | {sl:,.1f} | {pts(sl)} (1R) |" if sl else "",
            f"| :moneybag: Target 1 | {t2:,.1f} | {pts(t2)} (2R) |" if t2 else "",
            f"| :moneybag: Target 2 | {t4:,.1f} | {pts(t4)} (4R) |" if t4 else "",
            f"| :door: **Exit**: the stop follows from | {tf:,.1f} | {pts(tf)} |" if tf else "",
        ]
        if do == "WAIT" and any(rows[2:]):
            rows[0] = f"_If you still {verb}, at your own risk:_\n\n{rows[0]}"
        zone = payload.get("zone") or {}
        story = ""
        sure = "Probable" if do != "WAIT" else "Not confirmed:"
        if kind == "signal.confluence":
            side = "BUY" if payload.get("side") == "buy" else "SELL"
            story = (
                (
                    f":rotating_light: **STRONG probable {side}**"
                    if payload.get("strong") and do != "WAIT"
                    else f":dart: **{sure} {side}**"
                )
                + f": {payload.get('why', '')}.\n\n"
                "| Check | | Detail |\n|:---|:---:|:---|\n"
                + "\n".join(
                    f"| {c.get('name')}{' (x2)' if c.get('weight') == 2 else ''}"
                    f" | {':white_check_mark:' if c.get('ok') else ':x:'} | {c.get('detail')} |"
                    for c in payload.get("checklist") or []
                )
                + "\n"
            )
        elif kind == "signal.frvp":
            side = "BUY" if payload.get("side") == "buy" else "SELL"
            story = f":bar_chart: **FRVP POC retest, {side}**: {payload.get('why', '')}."
        elif kind == "signal.zone":
            story = f":construction: **Zone broken**: {payload.get('why', '')}."
            rows = []  # nothing to trade yet: the retest decides
        elif kind == "signal.failed":
            story = f":leftwards_arrow_with_hook: **Reversal failed**: {payload.get('why', '')}."
        elif kind == "signal.retest":
            side = "BUY" if payload.get("side") == "buy" else "SELL"
            story = (
                f":rotating_light: **{sure} {side}**: the {payload.get('after', 'missed idea')}"
                f" was retested and held: {payload.get('why', '')}."
            )
        elif kind == "signal.claude":
            side = "BUY" if payload.get("side") == "buy" else "SELL"
            story = (
                f":brain: **Claude's {side}** by {payload.get('strategy', '?')}:"
                f" {payload.get('why', '')}."
            )
            if payload.get("rules_say"):
                story += f"\n:warning: The timeframe rules would wait: {payload['rules_say']}."
        elif kind == "signal.reversal":
            story = (
                f":arrows_counterclockwise: **Possible trend reversal**: {payload.get('why', '')}."
            )
        elif zone:
            kind_z = "demand" if payload.get("side") == "buy" else "supply"
            formed = ""
            if zone.get("since"):
                t = datetime.fromtimestamp(int(zone["since"]), UTC) + timedelta(hours=5, minutes=30)
                formed = f" (formed {t:%d %b %H:%M} IST)"
            story = (
                f"There was a 30m **{kind_z} order block at {zone.get('btm'):,} to"
                f" {zone.get('top'):,}**{formed}; price came back into it and was"
                f" **rejected at {e:,.1f}**."
            )
        source = {
            "signal.ob": "OB zones strategy rules on the 7m chart (every rule met)",
            "signal.near": "30m OB zones; the OB zones strategy skipped it",
            "signal.reversal": "30m market structure (swing highs / lows)",
            "signal.failed": "30m market structure (swing highs / lows)",
            "signal.zone": "30m supply / demand zones",
            "signal.retest": f"the retest of a {payload.get('after') or 'missed idea'}",
            "signal.claude": "Claude, every 10 min, by the strategy of the week only",
            "signal.strong": "conviction score: trends (4h and 1h must agree), level, Claude,"
            " funding; 4h stop (manual trades)",
            "signal.calm": "a STRONG idea in a calm month, while an earlier STRONG still runs",
            "signal.frvp": "the chart's FRVP 1 (volume profile of the last big swing)",
            "signal.confluence": "the chart's indicators on 30m (trend, EMAs, structure,"
            " zones / trend lines / value area, candle, RSI)",
        }.get(kind, "")
        info = f"4h trend: **{payload.get('trend', '?')}**"
        if source:
            info = f":mag: **Source:** {source} · " + info
        if va:
            info += f" · value area {va.get('val'):,} to {va.get('vah'):,} (POC {va.get('poc'):,})"
        why = ""
        if kind in ("signal.reversal", "signal.retest", "signal.failed"):
            why = (
                f":warning: Against the 4h trend ({payload.get('trend', '?')}): early. "
                "**Enter at your own risk.**"
                if (payload.get("side") == "buy") != (payload.get("trend") == "up")
                else ":white_check_mark: With the 4h trend. **Enter at your own risk.**"
            )
        if kind == "signal.near":
            vt = payload.get("value_area_then") or {}
            why = (
                f":warning: **Skipped by the strategy:** {payload.get('why') or 'a filter'}"
                + (f" (value area then {vt.get('val'):,} to {vt.get('vah'):,})" if vt else "")
                + ". **Enter at your own risk.**"
            )
        g = payload.get("guide") or {}
        guide = ""
        if g:
            arrow = ":arrow_down:" if g.get("trend") == "down" else ":arrow_up:"
            what = f" · {g['zone']}" if g.get("zone") else ""
            guide = (
                f":ledger: **Guide** ({g.get('table')}): {arrow} {g.get('trend')} trend{what}"
                f" · {MOVES.get(str(g.get('move')), g.get('move'))} \u2192 {g.get('means')}"
                f" \u2192 **{g.get('do')}**"
            )
        # what to do first, then the levels, then why (engine/analysis/verdict.py: timeframes)
        call = payload.get("verdict_card") or ""
        also = payload.get("also") or []
        if call and also:
            call += "\n:heavy_plus_sign: **Also seen:** " + " · ".join(also)
        parts = [
            who,
            "",
            *(r for r in rows if r),
            "",
            story,
            *(["", call, ""] if call else []),
            guide,
            info,
            why,
            f"_{payload.get('note', '')}_",
        ]
        att["text"] = "\n".join(parts)
    elif kind in ("bot.open", "bot.close") and payload.get("strategy_name"):
        att["title"] = f"{icon} {title}"
        e, sl, tp = (
            num(payload.get("entry")),
            num(payload.get("stop_loss")),
            num(payload.get("take_profit")),
        )
        x = num(payload.get("exit"))

        def pts(v: Decimal | None) -> str:
            return f"{v - e:+,.1f}".replace("-", "\u2212") if v is not None and e else ""

        rows = [
            "| | Price | From entry |",
            "|:---|---:|---:|",
            f"| :dart: Entry | **{e:,.1f}** | |" if e else "",
            f"| :octagonal_sign: Stop-loss | {sl:,.1f} | {pts(sl)} |" if sl else "",
            (
                "| :moneybag: Take-profit | none | the stop follows the price |"
                if e and signaltext.no_target(float(e), float(tp))
                else f"| :moneybag: Take-profit | {tp:,.1f} | {pts(tp)} |"
            )
            if tp
            else "",
            f"| :checkered_flag: **Exit** | **{x:,.1f}** | {pts(x)} |" if x else "",
        ]
        side = "LONG" if payload.get("side") == "buy" else "SHORT"
        mode = str(payload.get("mode") or "").upper()
        who = (
            f":robot_face: **Strategy:** {payload['strategy_name']} · **{mode}** · {side}"
            f" {payload.get('size', '')} {payload.get('symbol', '')}"
        )
        real = mode == "LIVE"
        said = "with real money" if real else "with paper money, not real"
        did = f":information_source: The bot did this by itself, {said}. Nothing for you to do."
        lines = [who, did, "", *(r for r in rows if r)]
        if kind == "bot.close":
            pnl = num(payload.get("pnl"))
            held = ""
            if payload.get("opened_at"):
                mins = int(
                    (
                        datetime.now(UTC) - datetime.fromisoformat(payload["opened_at"])
                    ).total_seconds()
                    // 60
                )
                held = (
                    f" · held {mins // 60} h {mins % 60} min"
                    if mins >= 60
                    else f" · held {mins} min"
                )
            r = inr(pnl, rate, signed=True)
            lines += [
                "",
                f"**Result:** {payload.get('result', '')} · PnL **{dot(pnl)}{money(pnl)}**"
                + (f" ({r})" if r else "")
                + (f" · fees {payload['fees']}" if payload.get("fees") else "")
                + held,
            ]
            if payload.get("note"):
                lines.append(f"_{payload['note']}_")
        else:
            lines += ["", f"Risk {payload.get('risk', '')}"]
        att["text"] = "\n".join(lines)
    elif kind == "bot.report":
        att["title"] = f"{icon} {title}"
        att["text"] = (
            "\n\n".join(
                x for x in (payload.get("winner"), payload.get("table"), payload.get("totals")) if x
            )
            + "\n\n_R = P&L ÷ planned risk, fees included. Bot page → Analysis has the details._"
        )
    elif kind == "econ.event":
        att["author_name"] = f"Economic calendar · {payload.get('impact', '')} impact"
        att["title"] = f"{icon} {title}"
        if str(payload.get("link", "")).startswith("https://"):
            att["title_link"] = payload["link"]
        att["text"] = f"{payload.get('events', '')}\n_{payload.get('note', '')}_".strip()
    elif kind == "btc.move":
        att["title"] = f"{icon} {title}"
        att["text"] = f"From {payload.get('from', '?')} to {payload.get('price', '?')}."
    elif kind == "jarvis.proposal":
        att["title"] = f"{icon} {title}"
        att["text"] = (
            str(payload.get("note", ""))[:3000]
            + "\n\n**Approve or reject on the Jarvis screen** (approving asks for your"
            " authenticator code). Nothing changes until you do; it expires in 24 h."
        )
    elif kind == "jarvis.answer":
        att["title"] = f"{icon} {title}"
        att["text"] = (
            str(payload.get("note", ""))[:6000]
            + "\n\n_Jarvis: reads, may pause a book or stop trading; never places orders._"
        )
    elif kind == "jarvis.backtest":
        att["title"] = f"{icon} {title}"
        att["text"] = (
            str(payload.get("note", ""))[:3000]
            + "\n\n_A backtest only: no orders, no settings changed. Every strategy and symbol:"
            " Jarvis screen -> Backtest lab._"
        )
    elif kind == "verdict.morning":
        att["title"] = f"{icon} {title}"
        att["text"] = (
            str(payload.get("note", ""))[:4000]
            + "\n\n_A report only: nothing was placed or changed. Details: History -> Challenge._"
        )
    elif kind == "jarvis.research":
        att["title"] = f"{icon} {title}"
        att["text"] = (
            str(payload.get("note", ""))[:4000]
            + "\n\n_Research on spare Claude usage: ideas tested on our own records, older and"
            " newer half. Nothing changed and no orders; Jarvis brings what held to the plan._"
        )
    elif kind == "jarvis.desk":
        att["title"] = f"{icon} {title}"
        att["text"] = (
            str(payload.get("note", ""))[:4000]
            + "\n\n_Claude's own strategies, paper only: no real money. Bot -> Claude's ideas._"
        )
    elif kind == "jarvis.evolve":
        att["title"] = f"{icon} {title}"
        att["text"] = (
            str(payload.get("note", ""))[:2000]
            + "\n\n_Self-improvement, paper only: no real money. Weekly review page._"
        )
    elif kind == "jarvis.code":
        att["title"] = f"{icon} {title}"
        att["text"] = (
            str(payload.get("note", ""))[:2000]
            + "\n\n_Code changes: only you send, merge and deploy them, from the Jarvis screen"
            " -> Code changes (each needs your code)._"
        )
    elif kind == "news.major":
        att["author_name"] = f"{payload.get('source', '')} · {payload.get('topic', '')}".strip(" ·")
        att["title"] = f"{icon} {title.split(': ', 1)[-1]}"
        if str(payload.get("link", "")).startswith(("https://", "http://")):
            att["title_link"] = payload["link"]
        att["text"] = f"**Why it matters for BTC and gold:** {payload.get('why', '')}"
        if payload.get("terms"):
            att["text"] += f"\n_Matched: {payload['terms']}_"
    else:
        sev = {"critical": "**CRITICAL** · ", "important": ""}.get(severity, "")
        att["title"] = f"{icon} {sev}{title}"
        att["fields"], att["text"] = _fields(body)
        pnl = num(payload.get("realized_pnl") or payload.get("pnl"))
        if pnl is not None and pnl != 0:
            att["fields"].append(
                {"short": True, "title": "PnL", "value": f"{dot(pnl)}{money(pnl)}"}
            )
    if none := signaltext.no_call(kind):  # about the market only: never read as a buy or a sell
        att["text"] = f":white_circle: **{none}**\n{att.get('text') or ''}".strip()
    if payload.get("jarvis"):  # Jarvis's view of this event, in the same message
        view = f"**Jarvis:** {str(payload['jarvis'])[:3000]}"
        att["text"] = f"{att['text']}\n\n{view}" if att.get("text") else view
    if isinstance(payload.get("mm_actions"), list):
        att["actions"] = payload["mm_actions"]
    att["footer"] = f"TradeArena · {kind}"
    return {"attachments": [att]}


def trend_message(r: Any) -> dict[str, Any]:
    """Mattermost reply for /trend (r: engine.analysis.trend.Report)."""
    arrow = {
        "strong up": ":arrow_double_up:",
        "up": ":arrow_upper_right:",
        "neutral": ":left_right_arrow:",
        "down": ":arrow_lower_right:",
        "strong down": ":arrow_double_down:",
    }[r.bias]
    color = GREEN if "up" in r.bias else RED if "down" in r.bias else GREY
    tf_icon = {1: "🟢 up", -1: "🔴 down", 0: "⚪ mixed"}
    rows = [
        "| TF | Trend | Close vs EMA20 / 50 | RSI 14 | ATR % | 20 bars |",
        "|---|---|---|---|---|---|",
    ]
    for f in r.frames:
        rows.append(
            f"| {f.tf} | {tf_icon[f.trend]} | {f.ema20:,.1f} / {f.ema50:,.1f} | {f.rsi:.0f} |"
            f" {f.atr_pct:.2f} | {f.change_pct:+.2f}% |"
        )
    lines = [f"**What to do:** {r.action}"]
    lines += [f"- {n}" for n in r.notes]
    lines += ["", *rows]
    if r.news:
        lines += ["", "**Major crypto news (12 h):**"]
        lines += [
            f"- [{n['title']}]({n['link']}) · {n['source']}"
            for n in r.news
            if str(n.get("link", "")).startswith(("https://", "http://"))
        ]
    fields = [
        {
            "short": True,
            "title": "Bias",
            "value": f"{arrow} **{r.bias}** ({r.score:+d} of ±{r.max_score})",
        },
        {"short": True, "title": "Price", "value": f"{r.price:,.1f}"},
        {
            "short": True,
            "title": "Support / resistance (24 h)",
            "value": f"{r.support:,.1f} / {r.resistance:,.1f}"
            if r.support and r.resistance
            else "—",
        },
        {
            "short": True,
            "title": "Stop distance (1.5x ATR 1h)",
            "value": f"{r.stop_distance:,.1f} ({r.stop_distance / r.price * 100:.2f}%)"
            if r.stop_distance
            else "—",
        },
    ]
    if r.funding_pct is not None:
        fields.append({"short": True, "title": "Funding", "value": f"{r.funding_pct:+.4f}%"})
    return {
        "response_type": "in_channel",
        "attachments": [
            {
                "fallback": f"{r.symbol} {r.bias}: {r.action}",
                "color": color,
                "title": f"{arrow} {r.symbol} trend · {r.bias}",
                "fields": fields,
                "text": "\n".join(lines),
                "footer": "Rule-based read of the charts, not advice. Orders only in the app.",
            }
        ],
    }


def setup_message(
    s: dict[str, Any],
    actions: list[dict[str, Any]] | None = None,
    size: int | None = None,
    *,
    live: bool | None = None,
) -> dict[str, Any]:
    """An entry setup card (engine.analysis.entry.Setup.to_dict()) with optional buttons.
    `live`: what Place order sends (real money or testnet)."""
    long = s.get("side") == "buy"
    title = signaltext.headline("setup", {"setup": s}) or "Setup"
    color = {"ready": GREEN if long else RED, "wait": WAIT_AMBER}.get(s.get("status", ""), GREY)
    att: dict[str, Any] = {
        "fallback": f"{title}: {s.get('reason') or s.get('trigger')}",
        "color": color,
        "title": title,
    }
    lines = []
    if s.get("status") in ("ready", "wait"):  # the strategy (engine/analysis/entry.py)
        lines.append(":label: **Strategy:** Pullback setups (3m EMA)")
    if s.get("trigger"):
        lines.append(f"**Trigger:** {s['trigger']}")
    if s.get("reason"):
        lines.append(f"**Why not:** {s['reason']}")
    if s.get("status") in ("ready", "wait", "skip") and s.get("entry"):
        rr, rrf = s.get("rr", 0), s.get("rr_after_fees", 0)
        entry, sl, tp = float(s["entry"]), float(s["stop_loss"]), float(s["take_profit"])
        risk = abs(entry - sl) or 1.0

        def dist(v: float) -> str:
            return f"{v - entry:+,.1f}".replace("-", "\u2212")  # a real minus sign

        lines += [
            "",
            "| | Price | From entry |",
            "|:---|---:|---:|",
            f"| :dart: **Entry** (limit) | **{entry:,.1f}** | |",
            f"| :round_pushpin: Now | {float(s.get('price') or 0):,.1f} |"
            f" {dist(float(s.get('price') or entry))} |",
            f"| :octagonal_sign: **Stop-loss** | {sl:,.1f} | {dist(sl)} (1R) |",
            f"| :moneybag: **Take-profit** | {tp:,.1f} | {dist(tp)}"
            f" ({abs(tp - entry) / risk:.1f}R) |",
            "",
            "| Risk : Reward | After fees | Size |",
            "|:---:|:---:|:---:|",
            f"| **1 : {rr:.1f}** | 1 : {rrf:.2f} |"
            f" {f'**{size}** contracts' if size else '0 · Place order is off'} |",
        ]
        rows = []
        if actions:
            where = (
                "**LIVE · real money** on Delta"
                if live
                else "testnet (demo money)"
                if live is False
                else "your Delta account"
            )
            rows.append((
                ":inbox_tray: **Place order**",
                f"{where} · {size} contracts (Risk page default) · asks for your code"
                if size
                else "**off** (Default order size is 0). To place real orders from"
                " Mattermost: app → Risk → Order size → set a small **Default order size**"
                " (e.g. 10 to 50). Paper trading is not affected.",
            ))  # fmt: skip
        if rows:
            lines += ["", "| | |", "|:---|:---|"] + [f"| {a} | {b} |" for a, b in rows]
    if s.get("notes"):
        lines.append("")
    lines += [f"- {n}" for n in s.get("notes", [])]
    if s.get("valid_until"):
        vu = datetime.fromtimestamp(int(s["valid_until"]), UTC)
        ist = vu + timedelta(hours=5, minutes=30)
        lines += ["", f"_:hourglass_flowing_sand: Valid until {vu:%H:%M} UTC ({ist:%H:%M} IST)"
                  f" · id `{s.get('id', '')}`_"]  # fmt: skip
    att["text"] = "\n".join(lines)
    att["footer"] = "Rule-based setup, not advice."
    if actions:
        att["actions"] = actions
    return {"attachments": [att]}

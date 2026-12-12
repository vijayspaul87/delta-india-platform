"""Mattermost message layout: a coloured bar per message type, an icon, a short title and
tidy fields (Slack-compatible "attachments", which Mattermost renders). Mattermost has no
coloured text, so colour comes from the bar and green / red dots in the text.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any

GREEN, RED, ORANGE, BLUE, GREY = "#2EA043", "#D93F3F", "#F0883E", "#3B82F6", "#8B949E"
TOPIC_COLOR = {"crypto": "#F7931A", "forex": "#8B5CF6", "world": "#64748B"}
SEVERITY_COLOR = {"critical": RED, "important": ORANGE, "info": BLUE}
ICON = {
    "summary.daily": ":bar_chart:",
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
    "deploy.done": ":rocket:",
    "deploy.failed": ":boom:",
    "deploy.requested": ":package:",
    "monitor.firing": ":fire:",
    "monitor.resolved": ":ok:",
    "auth.new_device": ":key:",
    "recon.mismatch": ":warning:",
    "test": ":bell:",
}
HIDE = {"severity", "agent", "title", "link", "fills", "positions", "kill", "equity", "by"}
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


def color_for(kind: str, severity: str, payload: dict[str, Any]) -> str:
    if kind == "summary.daily":
        ch = num(payload.get("change_24h"))
        return GREY if not ch else GREEN if ch > 0 else RED
    if kind == "news.major":
        return TOPIC_COLOR.get(str(payload.get("topic")), GREY)
    if kind in ("fill", "position.opened"):
        side = str(payload.get("side") or "").lower()
        size = num(payload.get("size"))
        long = side == "buy" or (not side and size is not None and size > 0)
        return GREEN if long else RED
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
        if m and m.group(1).lower() not in HIDE:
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
    icon = ICON.get(kind.split(":")[0], ":information_source:")
    color = color_for(kind, severity, payload)
    att: dict[str, Any] = {"fallback": f"{title}\n{body}"[:1000], "color": color}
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
                "value": f"{eq:,.2f} USD" if eq is not None else "—",
            },
            {"short": True, "title": "24h change", "value": f"{dot(ch)}{money(ch)}"},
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
    elif kind == "news.major":
        att["author_name"] = f"{payload.get('source', '')} · {payload.get('topic', '')}".strip(" ·")
        att["title"] = f"{icon} {title.split(': ', 1)[-1]}"
        if str(payload.get("link", "")).startswith(("https://", "http://")):
            att["title_link"] = payload["link"]
        att["text"] = f"_Why it matters for BTC / ETH:_ {payload.get('why', '')}"
    else:
        sev = {"critical": "**CRITICAL** · ", "important": ""}.get(severity, "")
        att["title"] = f"{icon} {sev}{title}"
        att["fields"], att["text"] = _fields(body)
        pnl = num(payload.get("realized_pnl") or payload.get("pnl"))
        if pnl is not None and pnl != 0:
            att["fields"].append(
                {"short": True, "title": "PnL", "value": f"{dot(pnl)}{money(pnl)}"}
            )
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

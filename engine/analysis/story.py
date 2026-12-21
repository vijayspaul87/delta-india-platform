"""What's happening on the chart, in plain words, for free (no AI).

The chart's "What's happening" popup and Jarvis's `chart_story` tool read the same summary. It
adds up data the app already has:

- the multi-timeframe trend report (engine/analysis/trend.py): bias, RSI, recent range;
- smart money structure on the chart's timeframe (engine/analysis/smc.py): structure, the last
  break, premium / discount, the latest signal;
- big buyers and sellers (engine/analysis/bigflow.py): big trades of the last hour, buys vs
  sells, and the nearest walls in the order book.

Rules only, explainable, never a prediction: the bottom line is a reading of the data for the
owner to decide on. Nothing here places or proposes an order.
"""

from __future__ import annotations

import math
import time
from typing import Any

from engine.analysis.trend import Report

FLOW_S = 3600  # big trades of the last hour count as "now"
FLOW_LEAN = 1.5  # one side's big-trade dollars this many times the other's: that side leads
SIGNAL_FRESH_S = 3 * 3600  # an SMC signal newer than this is mentioned
NEAR_PCT = 0.15  # price this close (%) to a wall is "at" it
STOP_PAD_PCT = 0.1  # a stop goes this far (%) beyond the wall it hides behind


def _px(x: float) -> str:
    return f"{x:,.1f}" if x >= 100 else f"{x:,.2f}"


def _usd(x: float) -> str:
    if x >= 1e6:
        return f"${x / 1e6:.2f}M"
    if x >= 1e3:
        return f"${x / 1e3:.0f}k"
    return f"${x:.0f}"


def _point(topic: str, tone: int, text: str) -> dict[str, Any]:
    return {"topic": topic, "tone": tone, "text": text}


def _trend(r: Report) -> tuple[int, dict[str, Any]]:
    tone = 1 if "up" in r.bias else -1 if "down" in r.bias else 0
    tfs = ", ".join(f"{f.tf} {f.label}" for f in r.frames)
    word = {"strong up": "Strong up trend", "up": "Up trend", "neutral": "No clear trend",
            "down": "Down trend", "strong down": "Strong down trend"}[r.bias]  # fmt: skip
    return tone, _point("Trend", tone, f"{word} ({tfs}).")


def _momentum(r: Report) -> tuple[float | None, dict[str, Any] | None]:
    h1 = next((f for f in r.frames if f.tf == "1h"), None)
    if h1 is None or math.isnan(h1.rsi):
        return None, None
    v = h1.rsi
    if v >= 70:
        text = f"1h RSI {v:.0f}: overbought. Buying here is late; rises tend to pause."
        tone = -1
    elif v <= 30:
        text = f"1h RSI {v:.0f}: oversold. Selling here is late; drops tend to pause."
        tone = 1
    else:
        text = f"1h RSI {v:.0f}: neither stretched up nor down."
        tone = 0
    return v, _point("Momentum", tone, text)


def _structure(s: dict[str, Any], now: float) -> tuple[int, list[dict[str, Any]]]:
    out: list[dict[str, Any]] = []
    tr = s.get("trend")
    tone = 1 if tr == "up" else -1 if tr == "down" else 0
    m = s.get("minutes")
    parts = [f"{m}m structure {tr}" if tr in ("up", "down") else f"{m}m structure unclear"]
    ev = s.get("events") or []
    if ev:
        e = ev[-1]
        kind = "break of structure" if e["kind"] == "BOS" else "change of character"
        parts.append(f"last {kind} ({e['kind']}) {e['side']} through {_px(float(e['level']))}")
    rng = s.get("range")
    if rng:
        half = "upper (premium: dear)" if rng["zone"] == "premium" else "lower (discount: cheap)"
        parts.append(f"price in the {half} half of {_px(rng['low'])} - {_px(rng['high'])}")
    out.append(_point("Structure", tone, "; ".join(parts) + "."))
    sig = (s.get("signals") or [])[-1:]
    if sig and now - sig[0]["time"] <= SIGNAL_FRESH_S:
        x = sig[0]
        side = 1 if x["side"] == "buy" else -1
        out.append(_point(
            "Signal", side,
            f"Smart money {x['side'].upper()} idea at {_px(x['entry'])}, stop {_px(x['stop'])},"
            f" 2R target {_px(x['target_2r'])} ({round((now - x['time']) / 60)} min ago).",
        ))  # fmt: skip
    return tone, out


def _flow(d: dict[str, Any], now: float, price: float | None) -> tuple[int, list[dict[str, Any]]]:
    out: list[dict[str, Any]] = []
    recent = [t for t in d.get("trades") or [] if now - t["time"] <= FLOW_S]
    tone = 0
    if recent:

        def worth(t: dict[str, Any]) -> float:
            return float(t["usd"] if t.get("usd") is not None else t["size"])

        buys = sum(worth(t) for t in recent if t["side"] == "buy")
        sells = sum(worth(t) for t in recent if t["side"] == "sell")
        usd = all(t.get("usd") is not None for t in recent)
        fmt = _usd if usd else (lambda x: f"{x:,.0f} contracts")
        nb = sum(1 for t in recent if t["side"] == "buy")
        ns = len(recent) - nb
        if sells >= FLOW_LEAN * max(buys, 1e-9) and sells > 0:
            tone, lead = -1, "big sellers lead"
        elif buys >= FLOW_LEAN * max(sells, 1e-9) and buys > 0:
            tone, lead = 1, "big buyers lead"
        else:
            lead = "big buyers and sellers about even"
        out.append(_point(
            "Big trades", tone,
            f"Last hour: {nb} big {'buy' if nb == 1 else 'buys'} ({fmt(buys)}) and {ns} big"
            f" {'sell' if ns == 1 else 'sells'} ({fmt(sells)}): {lead}."
            " Red circles on the chart are big sells, green ones big buys.",
        ))  # fmt: skip
    else:
        out.append(_point("Big trades", 0, "No big trades in the last hour: the big players"
                                           " are quiet."))  # fmt: skip
    live = [w for w in d.get("walls") or [] if w.get("live")]
    if price is not None and live:
        below = [w for w in live if w["side"] == "buy" and w["price"] <= price]
        above = [w for w in live if w["side"] == "sell" and w["price"] >= price]
        bits = []
        if below:
            w = max(below, key=lambda w: w["price"])
            size = _usd(w["usd"]) if w.get("usd") is not None else f"{w['size']:,.0f} ct"
            bits.append(f"buy wall (support) {_px(w['price'])} ({size})")
        if above:
            w = min(above, key=lambda w: w["price"])
            size = _usd(w["usd"]) if w.get("usd") is not None else f"{w['size']:,.0f} ct"
            bits.append(f"sell wall (resistance) {_px(w['price'])} ({size})")
        if bits:
            out.append(_point("Walls", 0, "Nearest " + "; ".join(bits)
                              + ". A buy wall is buyers waiting (a floor: buy near it, stop"
                              " under it); a sell wall is sellers waiting (a ceiling: sell near"
                              " it, stop above it). Walls can be pulled, so treat them as"
                              " hints."))  # fmt: skip
    return tone, out


def _nearest(flow: dict[str, Any] | None, price: float | None) -> tuple[float | None, float | None]:
    """The nearest live buy wall at or below the price and sell wall at or above it."""
    live = [w for w in (flow or {}).get("walls") or [] if w.get("live")]
    if price is None:
        return None, None
    below = [w["price"] for w in live if w["side"] == "buy" and w["price"] <= price]
    above = [w["price"] for w in live if w["side"] == "sell" and w["price"] >= price]
    return (max(below) if below else None), (min(above) if above else None)


def _call(
    tone: int,
    price: float | None,
    hot: bool,
    cold: bool,
    walls: tuple[float | None, float | None],
    sup: float | None,
    res: float | None,
) -> dict[str, Any]:
    """BUY, SELL or WAIT, with where to get in, the stop and the target: from who is in control
    and where the walls (else the day's range) are. A reading, never an order."""
    if price is None:
        return {"side": "WAIT", "text": "Not enough data for a call."}
    bw, sw = walls
    floor = bw if bw is not None else sup
    ceil = sw if sw is not None else res
    near = price * NEAR_PCT / 100
    pad = price * STOP_PAD_PCT / 100
    fl = " (buy wall)" if bw is not None else ""
    cl = " (sell wall)" if sw is not None else ""
    if tone < 0:
        at_floor = floor is not None and price - floor <= near
        if cold or at_floor:
            why = "oversold" if cold or floor is None else f"sitting on support at {_px(floor)}{fl}"
            text = f"Sellers lead, but price is {why}: don't sell here."
            if ceil is not None:
                text += f" Sell a bounce to {_px(ceil)}{cl}, stop {_px(ceil + pad)}."
            if floor is not None:
                text += f" Or sell if a candle closes below {_px(floor)}."
            return {"side": "WAIT", "text": text}
        text = f"SELL near {_px(price)}" + (
            f" or on a bounce to {_px(ceil)}{cl}" if ceil is not None else ""
        )
        if ceil is not None:
            text += f"; stop {_px(ceil + pad)}"
        if floor is not None:
            text += f"; target {_px(floor)}{fl}"
        return {"side": "SELL", "text": text + "."}
    if tone > 0:
        at_ceil = ceil is not None and ceil - price <= near
        if hot or at_ceil:
            why = (
                "overbought"
                if hot or ceil is None
                else f"right under resistance at {_px(ceil)}{cl}"
            )
            text = f"Buyers lead, but price is {why}: don't buy here."
            if floor is not None:
                text += f" Buy a pullback to {_px(floor)}{fl}, stop {_px(floor - pad)}."
            if ceil is not None:
                text += f" Or buy if a candle closes above {_px(ceil)}."
            return {"side": "WAIT", "text": text}
        text = f"BUY near {_px(price)}" + (
            f" or on a pullback to {_px(floor)}{fl}" if floor else ""
        )
        if floor is not None:
            text += f"; stop {_px(floor - pad)}"
        if ceil is not None:
            text += f"; target {_px(ceil)}{cl}"
        return {"side": "BUY", "text": text + "."}
    text = "No side has control: nothing in the middle."
    if floor is not None:
        text += f" Buy near {_px(floor)}{fl} if it holds, stop {_px(floor - pad)}."
    if ceil is not None:
        text += f" Sell near {_px(ceil)}{cl} if it holds, stop {_px(ceil + pad)}."
    return {"side": "WAIT", "text": text}


def compose(
    symbol: str,
    report: Report | None,
    smc: dict[str, Any] | None,
    flow: dict[str, Any] | None,
    *,
    now: float | None = None,
) -> dict[str, Any]:
    """The summary: a headline, the points (each with a tone +1 / 0 / -1) and a bottom line."""
    now = time.time() if now is None else now
    points: list[dict[str, Any]] = []
    price = report.price if report else (smc or {}).get("price")
    t_tone = s_tone = f_tone = 0
    rsi = None
    if report:
        t_tone, p = _trend(report)
        points.append(p)
        rsi, mp = _momentum(report)
        if mp:
            points.append(mp)
    if smc and smc.get("last_bar"):
        s_tone, ps = _structure(smc, now)
        points += ps
    if flow:
        f_tone, pf = _flow(flow, now, price)
        points += pf
    if report and report.support and report.resistance:
        points.append(_point("Range", 0, f"Last day's range {_px(report.support)} -"
                                         f" {_px(report.resistance)}."))  # fmt: skip
    if not points:
        return {"symbol": symbol, "price": price, "tone": 0, "headline": "Not enough data yet",
                "points": [], "bottom_line": "Nothing to read yet: the chart needs more candles.",
                "ts": int(now)}  # fmt: skip

    score = 2 * t_tone + s_tone + f_tone
    tone = 1 if score >= 2 else -1 if score <= -2 else 0
    hot = rsi is not None and rsi >= 70
    cold = rsi is not None and rsi <= 30
    sup = report.support if report else None
    res = report.resistance if report else None
    if tone < 0:
        headline = "Sellers in control"
        if cold:
            bottom = ("Sellers in control but stretched: don't chase a sell here. Wait for a"
                      " bounce to sell, or for big buyers (green circles) and a break back up"
                      " before buying.")  # fmt: skip
        else:
            bottom = "Sellers in control: sells on bounces fit the trend; buying fights it."
        if res:
            bottom += f" The down view is wrong above {_px(res)}."
    elif tone > 0:
        headline = "Buyers in control"
        if hot:
            bottom = ("Buyers in control but stretched: don't chase a buy here. Wait for a"
                      " pullback to buy, or for big sellers (red circles) and a break back down"
                      " before selling.")  # fmt: skip
        else:
            bottom = "Buyers in control: buys on pullbacks fit the trend; selling fights it."
        if sup:
            bottom += f" The up view is wrong below {_px(sup)}."
    else:
        headline = "No clear direction"
        bottom = "Signals disagree: staying flat is fine"
        bottom += (f", or trade the range {_px(sup)} - {_px(res)} with small size."
                   if sup and res else ".")  # fmt: skip
    if f_tone and t_tone and f_tone != t_tone:
        who = "buyers" if f_tone > 0 else "sellers"
        bottom += f" Watch out: big {who} are pushing against the trend, a turn may be near."
    call = _call(tone, price, hot, cold, _nearest(flow, price), sup, res)
    return {
        "symbol": symbol,
        "price": price,
        "tone": tone,
        "headline": headline,
        "points": points,
        "bottom_line": bottom,
        "call": call,
        "ts": int(now),
    }


async def story(pool: Any, symbol: str, minutes: int = 15) -> dict[str, Any]:
    """Load the three reads and compose them; a read that fails is left out."""
    from engine.analysis import bigflow, smc, trend

    minutes = max(1, min(int(minutes), smc.MAX_MINUTES))
    report = await trend.load_report(pool, symbol)
    s = await smc.smc(pool, symbol, minutes, 2)
    flow = await bigflow.bigflow(pool, symbol, hours=2)
    out = compose(symbol, report, s, flow)
    out["minutes"] = minutes
    return out


def story_text(d: dict[str, Any]) -> str:
    """The summary as text for Jarvis and the chat."""
    lines = [f"What's happening on {d['symbol']}: {d['headline']}."]
    if d.get("call"):
        lines.append(f"Call: {d['call']['side']}. {d['call']['text']}")
    lines += [f"- {p['topic']}: {p['text']}" for p in d["points"]]
    lines.append(f"Bottom line: {d['bottom_line']} (A reading of the data, not advice.)")
    return "\n".join(lines)

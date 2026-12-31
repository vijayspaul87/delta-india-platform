"""The picture on a Mattermost alert: the last candles with entry, stop and target drawn on them.

The alert carries only a signed link (`link`); the API draws the picture when somebody looks
(api/routes/mattermost.py), from the candles up to the alert's own minute, so an old alert keeps
showing what was true then. Mattermost's image proxy fetches it over the internal network for a
signed-in reader: nothing new is reachable from the internet, and no picture is stored.

Candles are grey on purpose: green is only the profit side, red only the loss side.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from datetime import UTC, datetime, timedelta
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import quote

from engine.common import signaltext
from engine.common.mmactions import action_key
from engine.common.trading.livepnl import NAMES
from engine.strategies.ta import Bar, ema, resample

log = logging.getLogger(__name__)

PATH = "/integrations/mattermost/chart/"
BARS, WARMUP, EMA_N = 60, 60, 20
MINUTES = {"setup": 7, "signal.ob": 7, "signal.claude": 7, "signal.strong": 60, "signal.calm": 60,
           "signal.again": 60, "signal.confirm": 7}  # fmt: skip
W, H = 1080, 860
FONT = str(Path(__file__).parent / "fonts" / "Inter-Regular.ttf")  # the server has none
BG, GRID, INK, MUTED = "#1f2329", "#2e343c", "#f2f4f7", "#a3acb8"
UP, DOWN, LINE = "#d5dae1", "#7a8493", "#e8b84a"
GREEN, RED, BLUE = "#2ea043", "#d9443f", "#3b82f6"
CALL = {"BUY": GREEN, "SELL": RED, "WAIT": "#b7791f"}
PILL = {"BUY": 134, "SELL": 146, "WAIT": 160}  # as wide as the word


def spec(kind: str, p: dict[str, Any], now: float | None = None) -> dict[str, Any] | None:
    """What to draw for an alert; None when it has no entry and stop to show."""
    s = p.get("setup") if kind == "setup" else p
    if not isinstance(s, dict) or (kind != "setup" and kind not in signaltext.STRATEGY):
        return None
    if kind == "setup" and s.get("status") not in ("ready", "wait"):
        return None
    try:
        entry = float(s.get("entry") or 0)
        stop = float(s.get("stop_loss" if kind == "setup" else "stop") or 0)
        target = float(s.get("take_profit" if kind == "setup" else "target_2r") or 0)
    except (TypeError, ValueError):
        return None
    if not (s.get("symbol") and entry > 0 and stop > 0) or entry == stop:
        return None
    side = "BUY" if s.get("side") == "buy" else "SELL"
    if kind == "setup":
        call = side if s["status"] == "ready" else "WAIT"
    else:
        call = signaltext.call(kind, p)
    if target and signaltext.no_target(entry, target):
        target = 0
    return {
        "s": str(s["symbol"]),
        "m": MINUTES.get(kind, 30),
        "t": int(now or time.time()),
        "d": side,
        "c": call,
        "e": entry,
        "x": stop,
        "a": target,
    }


def _mac(key: bytes, body: str) -> str:
    return hmac.new(key, f"chart:{body}".encode(), hashlib.sha256).hexdigest()[:32]


def token(key: bytes, d: dict[str, Any]) -> str:
    raw = json.dumps(d, separators=(",", ":")).encode()
    body = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    return f"{body}.{_mac(key, body)}"


def read(key: bytes, tok: str) -> dict[str, Any] | None:
    body, _, mac = tok.rpartition(".")
    if not body or not hmac.compare_digest(mac.encode(), _mac(key, body).encode()):
        return None
    d = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    return d if isinstance(d, dict) else None


async def link(
    bus: Any, api_url: str, site_url: str, kind: str, p: dict[str, Any], now: float | None = None
) -> str | None:
    """The picture's address for a card, or None (no levels, no Mattermost address set, or
    anything going wrong: an alert is never held up or lost for its picture)."""
    if not site_url or bus is None:
        return None
    try:
        d = spec(kind, p, now)
        if d is None:
            return None
        url = f"{api_url.rstrip('/')}{PATH}{token(await action_key(bus), d)}.png"
        return f"{site_url.rstrip('/')}/api/v4/image?url={quote(url, safe='')}"
    except Exception:
        log.warning("no picture for a %s alert", kind, exc_info=True)
        return None


async def bars(pool: Any, d: dict[str, Any]) -> list[Bar]:
    """The candles up to the alert, never later ones."""
    m, t = int(d["m"]), datetime.fromtimestamp(int(d["t"]), UTC)
    rows = await pool.fetch(
        "SELECT ts, open, high, low, close FROM candles WHERE symbol = $1 AND resolution = '1m'"
        " AND NOT is_mark AND ts < $2 AND ts > $3 ORDER BY ts",
        d["s"],
        t,
        t - timedelta(minutes=m * (BARS + WARMUP)),
    )
    m1 = [Bar(int(r["ts"].timestamp()), float(r["open"]), float(r["high"]), float(r["low"]),
              float(r["close"])) for r in rows]  # fmt: skip
    return resample(m1, m)


class _Svg:
    """The few shapes the picture needs, as SVG."""

    def __init__(self) -> None:
        self.out = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}"'
            f' font-family="Inter"><rect width="{W}" height="{H}" fill="{BG}"/>'
        ]

    def rect(
        self, x0: float, y0: float, x1: float, y1: float, fill: str, r: int = 0, a: float = 1
    ) -> None:
        self.out.append(
            f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{x1 - x0:.1f}" height="{y1 - y0:.1f}"'
            f' rx="{r}" fill="{fill}" fill-opacity="{a}"/>'
        )

    def line(self, pts: list[tuple[float, float]], c: str, w: int, dash: bool = False) -> None:
        d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        self.out.append(
            f'<polyline points="{d}" fill="none" stroke="{c}" stroke-width="{w}"'
            f' stroke-linejoin="round"{" stroke-dasharray='11 11'" if dash else ""}/>'
        )

    def shape(self, pts: list[tuple[float, float]], c: str) -> None:
        d = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        self.out.append(f'<polygon points="{d}" fill="{c}"/>')

    def text(self, x: float, y: float, t: str, n: int, c: str = INK, at: str = "start") -> None:
        """`y` is the middle of the letters."""
        self.out.append(
            f'<text x="{x:.1f}" y="{y + n * 0.36:.1f}" font-size="{n}" fill="{c}"'
            f' text-anchor="{at}">{escape(t)}</text>'
        )

    def png(self) -> bytes:
        import resvg_py

        svg = "".join(self.out) + "</svg>"
        return bytes(
            resvg_py.svg_to_bytes(svg_string=svg, skip_system_fonts=True, font_files=[FONT])
        )


def _spread(ys: list[float], gap: float, lo: float, hi: float) -> list[float]:
    """Label positions (top to bottom) at least `gap` apart, inside lo..hi."""
    out = list(ys)
    for i in range(1, len(out)):
        out[i] = max(out[i], out[i - 1] + gap)
    if out and out[-1] > hi:
        out[-1] = hi
        for i in range(len(out) - 2, -1, -1):
            out[i] = min(out[i], out[i + 1] - gap)
    return [max(y, lo) for y in out]


def draw(d: dict[str, Any], candles: list[Bar]) -> bytes:
    """The PNG. Runs in a thread (api): well under a tenth of a second."""
    g = _Svg()
    m, side, call = int(d["m"]), d["d"], d["c"]
    entry, stop, target = float(d["e"]), float(d["x"]), float(d["a"])
    dec = 1 if entry >= 100 else 4
    frame = f"{m // 60}-hour" if m % 60 == 0 else f"{m}-minute"
    ist = datetime.fromtimestamp(int(d["t"]), UTC) + timedelta(hours=5, minutes=30)

    # what it says, in one line
    w = PILL[call]
    g.rect(28, 24, 28 + w, 92, CALL[call], r=14)
    g.text(28 + w / 2, 58, call, 44, "#ffffff", "middle")
    g.text(28 + w + 24, 58, NAMES.get(d["s"], d["s"]), 44)
    g.text(W - 28, 44, f"{frame} chart", 27, MUTED, "end")
    g.text(W - 28, 78, f"{ist:%d %b, %H:%M} IST", 27, MUTED, "end")

    top, bottom, left, x_now, x_box = 130.0, H - 40.0, 28.0, 620.0, 800.0
    show = candles[-BARS:]
    levels = [v for v in (entry, stop, target) if v]
    hi = max([*levels, *(b.high for b in show)])
    lo = min([*levels, *(b.low for b in show)])
    pad = (hi - lo) * 0.05 or 1.0
    hi, lo = hi + pad, lo - pad

    def y(v: float) -> float:
        return top + (hi - v) / (hi - lo) * (bottom - top)

    for i in range(5):
        gy = top + (bottom - top) * i / 4
        g.line([(left, gy), (x_box, gy)], GRID, 2)

    # the trade: from now on, profit side green, loss side red (pale while it is a WAIT)
    for v, c in ((stop, RED), (target, GREEN)):
        if v:
            y0, y1 = sorted((y(entry), y(v)))
            g.rect(x_now, y0, x_box, y1, c, a=0.2 if call == "WAIT" else 0.42)
            g.line([(x_now, y(v)), (x_box, y(v))], c, 5)
    up = side == "BUY"
    if not target:  # no fixed target: an arrow the way the trade should run
        y1, xm, k = top + 26 if up else bottom - 26, (x_now + x_box) / 2, 26 if up else -26
        g.line([(xm, y(entry)), (xm, y1 + k * 0.5)], GREEN, 8)
        g.shape([(xm, y1 - k * 0.6), (xm - 24, y1 + k), (xm + 24, y1 + k)], GREEN)
        g.text(x_box + 42, y1, "no fixed target", 25)

    if show:
        step = (x_now - 14 - left) / BARS
        x0 = x_now - 14 - step * len(show)
        for i, b in enumerate(show):
            cx = x0 + step * (i + 0.5)
            c = UP if b.close >= b.open else DOWN
            g.line([(cx, y(b.high)), (cx, y(b.low))], c, 2)
            ya, yb = sorted((y(b.open), y(b.close)))
            g.rect(cx - step * 0.36, ya, cx + step * 0.36, max(yb, ya + 2), c)
        if len(candles) >= EMA_N * 2:
            avg = ema([b.close for b in candles], EMA_N)[-len(show) :]
            # no average yet for the first candles (nan)
            g.line([(x0 + step * (i + 0.5), y(v)) for i, v in enumerate(avg) if v == v], LINE, 4)
            g.text(left + 4, bottom + 20, f"yellow line: average of {EMA_N} candles", 23, MUTED)
    else:
        g.text((left + x_now) / 2, (top + bottom) / 2, "no candles stored for this time", 28, MUTED,
               "middle")  # fmt: skip
    ye = y(entry)
    g.line([(left, ye), (x_now, ye)], BLUE, 3, dash=True)
    g.line([(x_now, ye), (x_box, ye)], BLUE, 5)

    def away(v: float) -> str:
        n = abs(v - entry)
        return f"{n:,.0f} points" if n >= 10 else f"{n:,.{dec}f} points"

    labels = [(entry, "Entry", BLUE, side.lower() + " here" if call != "WAIT" else "not yet"),
              (stop, "Stop", RED, f"lose {away(stop)}")]  # fmt: skip
    if target:
        labels.append((target, "Target", GREEN, f"make {away(target)}"))
    labels.sort(key=lambda r: -r[0])
    for (v, what, c, sub), ly in zip(
        labels, _spread([y(r[0]) for r in labels], 116, top + 40, bottom - 40), strict=True
    ):
        g.line([(x_box, y(v)), (x_box + 24, ly)], c, 4)
        g.rect(x_box + 22, ly - 50, x_box + 30, ly + 50, c, r=4)
        g.text(x_box + 42, ly - 34, what, 26, MUTED)
        g.text(x_box + 42, ly, f"{v:,.{dec}f}", 38)
        g.text(x_box + 42, ly + 35, sub, 25)
    return g.png()

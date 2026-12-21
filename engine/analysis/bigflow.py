"""Where the big buyers and sellers are: order book walls and big trades.

Two views, as on liquidity heatmaps (Bookmap, CoinGlass) and "big trades" bubbles:

- Walls (intent): large resting limit orders in the order book. The market data agent finds
  them in its full local book (`find_walls`) every `WALL_EVERY_S` and stores them in
  `book_walls`. A wall can be pulled without trading, so a wall that stood a long time and is
  still there counts for more than one that just appeared.
- Big trades (fact): market orders that actually filled. One order that sweeps several price
  levels arrives as several prints in the same second, so prints are grouped per second and
  side; a group is big when it is far above the usual size (`BIG_PCTL` percentile and
  `BIG_X_MEDIAN` x the median) over the window. `side` is the aggressor: a big buy is a buyer
  taking offers.

Sizes are in contracts (docs.delta.exchange: "for derivatives -> number of contracts");
notional dollars = contracts x the product's contract_value x price.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from statistics import median
from typing import Any

BAND_PCT = 1.5  # walls are looked for within this % of the price
BUCKET_PCT = 0.05  # levels are pooled into buckets this % of the price wide
WALL_X_MEDIAN = 4.0  # a bucket is a wall at this many times the side's median bucket
WALLS_PER_SIDE = 3
MIN_BUCKETS = 5  # too thin a side to judge
WALL_EVERY_S = 30.0
BIG_PCTL = 0.99
BIG_X_MEDIAN = 10.0
PCTL_MIN = 200  # fewer trade groups than this: the x-median rule alone
BIG_MAX = 80  # the biggest this many groups are returned


def find_walls(
    bids: list[tuple[Decimal, Decimal]],
    asks: list[tuple[Decimal, Decimal]],
    *,
    band_pct: float = BAND_PCT,
    bucket_pct: float = BUCKET_PCT,
    x_median: float = WALL_X_MEDIAN,
    per_side: int = WALLS_PER_SIDE,
) -> list[dict[str, Any]]:
    """The walls in one book: per side, the buckets at least `x_median` x the side's median
    bucket (top `per_side` by size). Each: side, price (the biggest level in the bucket),
    bucket (the bucket's near edge), size (contracts in the bucket), mult (x the median)."""
    if not bids or not asks:
        return []
    best_bid = max(p for p, _ in bids)
    best_ask = min(p for p, _ in asks)
    if best_bid >= best_ask:
        return []  # a crossed book cannot be read
    mid = float(best_bid + best_ask) / 2
    width = mid * bucket_pct / 100
    lo, hi = mid * (1 - band_pct / 100), mid * (1 + band_pct / 100)
    out: list[dict[str, Any]] = []
    for side, levels in (("buy", bids), ("sell", asks)):
        buckets: dict[int, list[float]] = {}  # key -> [size, top level size, its price]
        for p, s in levels:
            price, size = float(p), float(s)
            if size <= 0 or not lo <= price <= hi:
                continue
            k = math.floor(price / width) if side == "buy" else math.ceil(price / width)
            b = buckets.setdefault(k, [0.0, 0.0, price])
            b[0] += size
            if size > b[1]:
                b[1], b[2] = size, price
        if len(buckets) < MIN_BUCKETS:
            continue
        med = median(b[0] for b in buckets.values())
        if med <= 0:
            continue
        big = [(k, b) for k, b in buckets.items() if b[0] >= x_median * med]
        big.sort(key=lambda kb: -kb[1][0])
        for k, b in big[:per_side]:
            out.append(
                {
                    "side": side,
                    "price": b[2],
                    "bucket": round(k * width, 8),
                    "size": b[0],
                    "mult": round(b[0] / med, 1),
                }
            )
    return out


def big_trades(
    groups: list[dict[str, Any]],
    *,
    pctl: float = BIG_PCTL,
    x_median: float = BIG_X_MEDIAN,
    top: int = BIG_MAX,
) -> tuple[list[dict[str, Any]], float]:
    """The big ones among per-second trade groups ({ts, side, size, price, prints}): at least
    `x_median` x the median group, and (with `PCTL_MIN` groups or more) the `pctl`
    percentile. Returns them oldest first (the biggest `top` only) and the threshold used."""
    sizes = sorted(float(g["size"]) for g in groups)
    if len(sizes) < 20:
        return [], 0.0
    cut = x_median * median(sizes)
    if len(sizes) >= PCTL_MIN:  # the percentile means something only with enough trades
        cut = max(cut, sizes[min(len(sizes) - 1, int(len(sizes) * pctl))])
    big = [g for g in groups if float(g["size"]) >= cut]
    big = sorted(big, key=lambda g: -float(g["size"]))[:top]
    big.sort(key=lambda g: g["ts"])
    return big, cut


def _walls_view(rows: list[Any], newest: datetime | None) -> list[dict[str, Any]]:
    """book_walls rows (ts, side, price, bucket, size, mult) -> one entry per wall: where, how
    big now and at most, since when, and whether it is still in the book."""
    # The bucket grid is a % of the price, so it shifts a little whenever the price moves: a
    # sighting within one bucket width of a wall on the same side is that wall again.
    walls: list[dict[str, Any]] = []
    for r in sorted(rows, key=lambda r: r["ts"]):
        bucket = float(r["bucket"])
        near = float(r["price"]) * BUCKET_PCT / 100
        same = [x for x in walls if x["side"] == r["side"] and abs(x["bucket"] - bucket) <= near]
        w = min(same, key=lambda x: abs(x["bucket"] - bucket)) if same else None
        if w is None:
            w = {"side": r["side"], "first": r["ts"], "seen": 0, "max_size": 0.0}
            walls.append(w)
        if w.get("last") == r["ts"]:  # two buckets of one snapshot: keep the bigger
            if float(r["size"]) <= w["size"]:
                continue
            w["seen"] -= 1
        w["bucket"] = bucket
        w["seen"] += 1
        w["last"] = r["ts"]
        w["price"] = float(r["price"])
        w["size"] = float(r["size"])
        w["mult"] = float(r["mult"])
        w["max_size"] = max(w["max_size"], float(r["size"]))
    out = []
    for w in walls:
        w["live"] = newest is not None and w["last"] >= newest
        w["minutes"] = round((w["last"] - w["first"]).total_seconds() / 60, 1)
        out.append(w)
    # live walls first, then by size
    out.sort(key=lambda w: (not w["live"], -w["size"]))
    return out


async def bigflow(
    pool: Any, symbol: str, *, hours: float = 24, wall_minutes: int = 120
) -> dict[str, Any]:
    """Walls (live, and recent ones that were pulled) and the big trades of `symbol`."""
    now = datetime.now(UTC)
    cv = await pool.fetchval("SELECT contract_value FROM products WHERE symbol = $1", symbol)
    cv_f = float(cv) if cv is not None else None
    rows = await pool.fetch(
        "SELECT ts, side, price, bucket, size, mult FROM book_walls "
        "WHERE symbol = $1 AND ts > $2 ORDER BY ts",
        symbol,
        now - timedelta(minutes=wall_minutes),
    )
    newest = max((r["ts"] for r in rows), default=None)
    # a wall must be in the newest record, and that record must be fresh, to count as live
    if newest is not None and (now - newest).total_seconds() > 3 * WALL_EVERY_S:
        newest = None
    walls = _walls_view(rows, newest)
    grows = await pool.fetch(
        "SELECT date_trunc('second', ts) AS t,"
        " CASE WHEN buyer_role = 'taker' THEN 'buy' ELSE 'sell' END AS side,"
        " sum(size) AS size, sum(price * size) / nullif(sum(size), 0) AS price, count(*) AS n "
        "FROM ticks WHERE symbol = $1 AND ts > $2 GROUP BY 1, 2",
        symbol,
        now - timedelta(hours=hours),
    )
    groups = [
        {
            "ts": r["t"],
            "side": r["side"],
            "size": float(r["size"]),
            "price": float(r["price"] or 0),
            "prints": int(r["n"]),
        }
        for r in grows
    ]
    big, cut = big_trades(groups)

    def usd(size: float, price: float) -> float | None:
        return round(size * cv_f * price, 2) if cv_f else None

    for w in walls:
        w["usd"] = usd(w["size"], w["price"])
    trades = [
        {
            "time": int(g["ts"].timestamp()),
            "side": g["side"],
            "size": g["size"],
            "price": round(g["price"], 6),
            "prints": g["prints"],
            "usd": usd(g["size"], g["price"]),
        }
        for g in big
    ]
    return {
        "symbol": symbol,
        "contract_value": cv_f,
        "hours": hours,
        "threshold": cut,
        "trades": trades,
        "walls": [
            {
                **{k: w[k] for k in ("side", "price", "size", "max_size", "mult", "live")},
                "usd": w["usd"],
                "minutes": w["minutes"],
                "seen": w["seen"],
                "first": int(w["first"].timestamp()),
                "last": int(w["last"].timestamp()),
            }
            for w in walls[:20]
        ],
    }


def _money(x: float | None, size: float) -> str:
    if x is None:
        return f"{size:,.0f} contracts"
    return f"${x / 1e6:.2f}M" if x >= 1e6 else f"${x / 1e3:.0f}k"


def bigflow_text(d: dict[str, Any]) -> str:
    """Plain words for Jarvis and the chat: the walls near the price and the latest big trades,
    with what they usually mean."""
    sym = d["symbol"]
    lines = [f"Big buyers and sellers on {sym}:"]
    live = [w for w in d["walls"] if w["live"]]
    if live:
        lines.append("Walls in the order book now (resting limit orders, intent: can be pulled):")
        for w in live[:6]:
            who = "BUY wall (support)" if w["side"] == "buy" else "SELL wall (resistance)"
            lines.append(
                f"- {who} at {w['price']:g}: {_money(w['usd'], w['size'])}, "
                f"{w['mult']:g}x the usual level, standing {w['minutes']:g} min"
            )
    else:
        lines.append("No walls in the order book now (none recorded in the last 90 s).")
    pulled = [w for w in d["walls"] if not w["live"] and w["seen"] >= 4]
    if pulled:
        w = pulled[0]
        lines.append(
            f"Pulled recently: a {w['side']} wall at {w['price']:g} "
            f"({_money(w['usd'], w['max_size'])}) stood {w['minutes']:g} min and is gone: "
            "it may have been bait (spoofing) or filled."
        )
    t = d["trades"]
    if t:
        buys = sum(x["usd"] or x["size"] for x in t if x["side"] == "buy")
        sells = sum(x["usd"] or x["size"] for x in t if x["side"] == "sell")
        lines.append(
            f"Big trades in the last {d['hours']:g} h (market orders that filled, fact): "
            f"{sum(1 for x in t if x['side'] == 'buy')} big buys, "
            f"{sum(1 for x in t if x['side'] == 'sell')} big sells; "
            f"{'buyers' if buys >= sells else 'sellers'} heavier."
        )
        for x in t[-5:]:
            when = datetime.fromtimestamp(x["time"], UTC).strftime("%d %b %H:%M UTC")
            lines.append(
                f"- {when}: big {x['side'].upper()} {_money(x['usd'], x['size'])} at {x['price']:g}"
            )
    else:
        lines.append(f"No big trades in the last {d['hours']:g} h.")
    lines.append(
        "Reading it: a wall the price stalls at is real support / resistance; a wall that "
        "vanishes as price nears was bait. Big buys at a low (or sells at a high) with the price "
        "holding there show absorption by a big player."
    )
    return "\n".join(lines)

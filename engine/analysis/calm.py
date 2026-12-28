"""The calm-month rule: is this symbol's last month quieter than usual?

STRONG ideas did better in calm months on prices the rule was not made from (bitcoin 2024, ether and
solana: +0.19R a trade for all, +0.37R for the calm ones), promising but not proven
(docs/strategies/calm_month.md). So it has its own paper bot, `conviction_calm`, beside the STRONG
one.

The rule, as tested: the spread (standard deviation) of the last 672 hourly closes over the price
now. Calm = at or below the middle of the same number over the last 365 days. Closed hours only,
and at least 90 days of the number, or the answer is "not known" and nothing is traded.
"""

from __future__ import annotations

import logging
import math
from datetime import UTC, datetime, timedelta
from statistics import median
from typing import Any

from engine.common.config import Settings

log = logging.getLogger(__name__)

SYMBOLS = ("BTCUSD", "XAUTUSD")
HOUR = 3600
WIN = 28 * 24  # hours in the measure
MEMORY = 365 * 24  # hours it is compared with
MIN_KNOWN = 90 * 24  # hours of the measure needed before it says anything
COVER = 0.9  # a window with more missing hours than this says nothing
STALE = timedelta(hours=6)  # the newest closed hour may not be older
DAYS = 365 + 28 + 1


def spread(closes: list[float | None]) -> list[float | None]:
    """The measure at each hour; `closes` one per hour, None where no candle is stored (the last
    price then stands). None where the window is not full or has too many holes."""
    out: list[float | None] = []
    base = next((c for c in closes if c), 0.0)  # sums around it keep their precision
    filled: list[float] = []
    real: list[int] = []
    s = q = 0.0
    n = 0
    last = base
    for i, c in enumerate(closes):
        last = c if c else last
        x = last - base
        filled.append(x)
        real.append(1 if c else 0)
        s, q, n = s + x, q + x * x, n + real[-1]
        if i >= WIN:
            y = filled[i - WIN]
            s, q, n = s - y, q - y * y, n - real[i - WIN]
        ok = i >= WIN - 1 and n >= COVER * WIN and last > 0
        out.append(math.sqrt(max(q / WIN - (s / WIN) ** 2, 0.0)) / last if ok else None)
    return out


def judge(closes: list[float | None]) -> dict[str, Any]:
    """{calm: True / False / None (not known), now, usual (both in % of the price), days}."""
    v = spread(closes)
    seen = [x for x in v[-(MEMORY + 1) :] if x is not None]
    now = v[-1] if v else None
    known = now is not None and len(seen) >= MIN_KNOWN
    usual = median(seen) if known else None
    return {
        "calm": now <= usual if now is not None and usual is not None else None,
        "now": None if now is None else round(now * 100, 2),
        "usual": None if usual is None else round(usual * 100, 2),
        "days": len(seen) // 24,
    }  # fmt: skip


async def state(pool: Any, symbol: str, now: datetime | None = None) -> dict[str, Any]:
    """The rule for one symbol at `now`, from the stored 1h candles."""
    now = now or datetime.now(UTC)
    rows = await pool.fetch(
        "SELECT extract(epoch FROM ts)::bigint / 3600 AS h, close::float8 AS c FROM candles"
        " WHERE symbol = $1 AND resolution = '1h' AND NOT is_mark AND ts >= $2 AND ts <= $3"
        " ORDER BY ts",
        symbol, now - timedelta(days=DAYS), now - timedelta(hours=1),
    )  # fmt: skip
    if not rows or now.timestamp() - (rows[-1]["h"] + 1) * HOUR > STALE.total_seconds():
        return judge([])
    got = {int(r["h"]): float(r["c"]) for r in rows}
    return judge([got.get(h) for h in range(int(rows[0]["h"]), int(rows[-1]["h"]) + 1)])


def words(s: dict[str, Any]) -> str:
    if s["calm"] is None:
        have = f"{s['days']} of the {MIN_KNOWN // 24} days needed are stored"
        return f"not known yet ({have})"
    return (f"{'calm' if s['calm'] else 'not calm'}: prices spread {s['now']:.1f}% over 28 days,"
            f" usual {s['usual']:.1f}%")  # fmt: skip


async def fill(settings: Settings, pool: Any, symbols: list[str], now: datetime) -> int:
    """Download the 1h candles the rule looks back on (public prices, no key; about 5 requests a
    symbol). The market data agent keeps them going, this fills the past. How many were stored."""
    from engine.common.delta.client import DeltaClient
    from engine.common.marketdata.backfill import backfill_candles
    from engine.common.marketdata.store import MarketDataStore

    end = int(now.timestamp()) // HOUR * HOUR
    n = 0
    try:
        async with DeltaClient.from_settings(settings) as client:
            for sym in symbols:
                n += await backfill_candles(client, MarketDataStore(pool), sym, "1h",
                                            end - DAYS * 86400, end, now_s=end)  # fmt: skip
    except Exception:
        log.exception("the hourly history for the calm-month rule could not be loaded")
    return n

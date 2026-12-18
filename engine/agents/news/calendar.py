"""Economic calendar (US CPI, FOMC, NFP, PCE, GDP, jobless claims ...) and BTC fast moves.

Calendar: the public ForexFactory weekly JSON (ECON_CALENDAR_URL), a list of objects like
  {"title": "CPI m/m", "country": "USD", "date": "2026-12-15T08:30:00-05:00",
   "impact": "High", "forecast": "0.3%", "previous": "0.2%"}
Parsed tolerantly: unknown fields are ignored, bad rows skipped. The feed has no "actual"
value, so the release alert says "released now" with forecast / previous; the number itself
is in the headlines a minute later (news feed).

Alerts per release time (events at the same minute are grouped): 30 min before, 5 min before
and at release. Each stage is sent once (remembered in econ_events.alerted), and only while it
is fresh, so a restart never replays old ones. Read-only: no trading.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from engine.common import jsonx
from engine.common.bus import RedisBus
from engine.common.trading.streams import ALERTS

log = logging.getLogger("news.calendar")
CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
MAX_BYTES = 2_000_000
# (stage name, seconds before release)
STAGES = (("30m", 1800), ("5m", 300), ("now", 0))
FRESH_S = 600  # a stage missed by more than this is skipped, not sent late
# Medium-impact USD events that still move BTC; every high-impact USD event is kept anyway.
KEY = re.compile(
    r"\bcpi\b|\bppi\b|\bpce\b|\bfomc\b|federal funds|fed chair|powell|non-farm|nfp|"
    r"unemployment|jobless|claims|\bgdp\b|retail sales|ism\b|jolts|consumer sentiment",
    re.I,
)
IMPACTS = ("High", "Medium", "Low", "Holiday")


@dataclass(frozen=True)
class Event:
    title: str
    country: str
    at: datetime
    impact: str
    forecast: str
    previous: str

    @property
    def id(self) -> str:
        key = f"{self.country}|{self.title}|{self.at.isoformat()}"
        return hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:20]


def _s(v: Any, n: int = 40) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def parse_calendar(body: bytes, countries: Iterable[str] = ("USD",)) -> list[Event]:
    """Feed JSON -> the events that matter for BTC: high impact, or a key US release."""
    want = {c.upper() for c in countries}
    try:
        rows = jsonx.loads(body)
    except jsonx.JSONDecodeError:
        return []
    if isinstance(rows, dict):  # tolerate {"events": [...]}
        rows = rows.get("events") or rows.get("data") or []
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        country = _s(r.get("country"), 8).upper()
        title = _s(r.get("title") or r.get("event"), 120)
        impact = _s(r.get("impact"), 10).capitalize()
        try:
            at = datetime.fromisoformat(_s(r.get("date"), 40).replace("Z", "+00:00"))
        except ValueError:
            continue
        if at.tzinfo is None or not title or country not in want:
            continue
        if impact != "High" and not KEY.search(title):
            continue
        if impact == "Holiday":
            continue
        out.append(
            Event(
                title,
                country,
                at.astimezone(UTC),
                impact if impact in IMPACTS else "Medium",
                _s(r.get("forecast")),
                _s(r.get("previous")),
            )
        )
    return out


def due_stages(at: datetime, now: datetime, done: Iterable[str]) -> list[str]:
    """Stages whose time has come (and is still fresh) and that were not sent yet.
    Only the latest due stage is returned, so a late start does not send three at once."""
    sent = set(done)
    due = [
        name
        for name, before in STAGES
        if name not in sent
        and 0 <= (now - at + timedelta(seconds=before)).total_seconds() < FRESH_S
    ]
    return due[-1:]


MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def ff_day_link(at: datetime) -> str:
    """ForexFactory's calendar for the event's US day (New York, UTC-5): release details and
    the actual number once out (the free feed has no per-event links)."""
    d = at.astimezone(UTC) - timedelta(hours=5)
    return f"https://www.forexfactory.com/calendar?day={MONTHS[d.month - 1]}{d.day}.{d.year}"


def _ist(t: datetime) -> str:
    return (t + timedelta(hours=5, minutes=30)).strftime("%H:%M IST")


def stage_alert(stage: str, events: list[Event]) -> dict[str, Any]:
    """ALERTS payload for one release time (all events at that minute)."""
    at = events[0].at
    when = {"30m": "in 30 min", "5m": "in 5 min", "now": "RELEASED NOW"}[stage]
    names = ", ".join(e.title for e in events)
    lines = [
        f"{e.title}: forecast {e.forecast or 'n/a'} · previous {e.previous or 'n/a'}"
        for e in events
    ]
    tip = {
        "30m": "Expect a fast spike and wide spreads at release. Check stops; avoid new entries"
        " just before it.",
        "5m": "Release in 5 minutes: spreads widen and stops can slip.",
        "now": "Numbers are out: the first move often reverses. Actual figures follow in the news"
        " headlines.",
    }[stage]
    return {
        "severity": "important",
        "title": f"{'US ' if events[0].country == 'USD' else events[0].country + ' '}"
        f"{names[:120]} {when} ({at.strftime('%H:%M UTC')} / {_ist(at)})",
        "agent": f"econ:{at.strftime('%Y%m%d%H%M')}:{stage}",
        "stage": stage,
        "at": at.isoformat(),
        "impact": "High" if any(e.impact == "High" for e in events) else events[0].impact,
        "events": "\n".join(lines),
        "note": tip,
        "link": ff_day_link(at),
    }


def btc_move(closes: list[Decimal], pct: float) -> float | None:
    """Percent change first -> last close, if at least `pct` either way."""
    if len(closes) < 2 or closes[0] <= 0:
        return None
    chg = float((closes[-1] - closes[0]) / closes[0] * 100)
    return chg if abs(chg) >= pct else None


@dataclass
class Calendar:
    """Refreshes the calendar, sends the stage alerts and the BTC fast-move alerts."""

    pool: Any
    bus: RedisBus
    http: Any
    url: str = CALENDAR_URL
    refresh_s: float = 3600
    btc_symbol: str = "BTCUSD"
    btc_move_pct: float = 1.0  # 0 = off
    btc_window_min: int = 15
    btc_cooldown_s: float = 1800
    _next_refresh: float = 0.0
    _last_move: float = float("-inf")  # monotonic time starts near 0 at boot

    async def refresh(self) -> int:
        r = await self.http.get(self.url, headers={"User-Agent": "TradeArena calendar reader"})
        r.raise_for_status()
        if len(r.content) > MAX_BYTES:
            raise ValueError("calendar larger than allowed")
        events = parse_calendar(r.content)
        for e in events:
            await self.pool.execute(
                "INSERT INTO econ_events (id, title, country, at, impact, forecast, previous)"
                " VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT (id) DO UPDATE SET"
                " impact = EXCLUDED.impact, forecast = EXCLUDED.forecast,"
                " previous = EXCLUDED.previous, updated_at = now()",
                e.id, e.title, e.country, e.at, e.impact, e.forecast, e.previous,
            )  # fmt: skip
        await self.pool.execute("DELETE FROM econ_events WHERE at < now() - interval '30 days'")
        return len(events)

    async def send_due(self, now: datetime | None = None) -> int:
        now = now or datetime.now(UTC)
        rows = await self.pool.fetch(
            "SELECT id, title, country, at, impact, forecast, previous, alerted FROM econ_events"
            " WHERE at BETWEEN $1 AND $2 ORDER BY at, title",
            now - timedelta(seconds=FRESH_S),
            now + timedelta(seconds=STAGES[0][1] + 60),
        )
        groups: dict[datetime, list[dict[str, Any]]] = {}
        for r in rows:
            groups.setdefault(r["at"], []).append(dict(r))
        sent = 0
        for at, rs in groups.items():
            done = set(rs[0]["alerted"] or [])
            for stage in due_stages(at, now, done):
                events = [
                    Event(r["title"], r["country"], at, r["impact"], r["forecast"], r["previous"])
                    for r in rs
                ]
                # mark every stage up to this one, so skipped earlier ones are never sent late
                upto = [n for n, _ in STAGES[: [n for n, _ in STAGES].index(stage) + 1]]
                await self.pool.execute(
                    "UPDATE econ_events SET alerted = ARRAY(SELECT DISTINCT unnest(alerted || $2))"
                    " WHERE id = ANY($1)",
                    [r["id"] for r in rs],
                    upto,
                )
                await self.bus.publish_json(ALERTS, "econ.event", stage_alert(stage, events))
                sent += 1
        return sent

    async def check_btc(self) -> float | None:
        if self.btc_move_pct <= 0 or time.monotonic() - self._last_move < self.btc_cooldown_s:
            return None
        rows = await self.pool.fetch(
            "SELECT close FROM candles WHERE symbol = $1 AND resolution = '1m' AND NOT is_mark"
            " AND ts >= now() - make_interval(mins => $2) ORDER BY ts",
            self.btc_symbol,
            self.btc_window_min + 1,
        )
        closes = [Decimal(str(r["close"])) for r in rows]
        chg = btc_move(closes, self.btc_move_pct)
        if chg is None:
            return None
        self._last_move = time.monotonic()
        up = chg > 0
        await self.bus.publish_json(
            ALERTS,
            "btc.move",
            {
                "severity": "important",
                "title": f"BTC {'up' if up else 'down'} {chg:+.2f}% in {self.btc_window_min} min"
                f" (now {closes[-1]:,.0f})",
                "symbol": self.btc_symbol,
                "change_pct": round(chg, 2),
                "price": str(closes[-1]),
                "from": str(closes[0]),
            },
        )
        return chg

    async def tick(self) -> None:
        if self.url.startswith("https://") and time.monotonic() >= self._next_refresh:
            self._next_refresh = time.monotonic() + self.refresh_s
            try:
                n = await self.refresh()
                log.info("calendar refreshed", extra={"events": n})
            except Exception as e:  # keep the last stored calendar
                self._next_refresh = time.monotonic() + 600
                log.warning("calendar refresh failed", extra={"error": str(e)[:200]})
        await self.send_due()
        await self.check_btc()

"""Alert agent (PLAN.md §4.7): consumes alerts and account events, routes by severity.

Routing (each severity also goes to the lower-severity channels, so nothing is missed if a
channel is down or not configured):
  info      -> Mattermost                     (fills)
  important -> + Web Push + ntfy (high)       (positions opened/closed, risk rejects,
                                               order failed, agent recovered, kill released)
  critical  -> + ntfy urgent                  (kill switch, liquidation risk, reconciliation
                                               mismatch, agent down, new-device login)
Every alert is written to alert_log with the per-channel result. Duplicates (same kind and
subject) within `dedupe_s` are suppressed. Watched agents that stop reporting health for
`alert_agent_down_s` raise `agent.down`. Healthchecks.io gets a ping every minute (to /fail
while an agent is down), so a dead server is noticed from outside.
"""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol

import asyncpg

from engine.agents.alerts.botreport import build_bot_report
from engine.agents.alerts.channels import Alert
from engine.agents.alerts.pnlticker import Ticker
from engine.agents.alerts.summary import build_summary
from engine.agents.alerts.weekly import build_weekly
from engine.common import alertroute, hoststats, jsonx, signaltext
from engine.common.bus import RedisBus
from engine.common.trading.limits import LimitStore
from engine.common.trading.pricealerts import check_price_alerts
from engine.common.trading.state import latest_mark
from engine.common.trading.streams import ALERTS, OUTCOMES
from engine.jarvis import triggers as jarvis_triggers

log = logging.getLogger(__name__)

AGENT = "alerts"
GROUP = "alerts"
STREAMS = [ALERTS, OUTCOMES, "acct.fills", "acct.positions"]
WATCHED = ("market_data", "risk", "execution", "reconciliation")
SEVERITIES = ("info", "important", "critical")

# Default severity per kind when the publisher does not say.
DEFAULT_SEVERITY: dict[str, str] = {
    "kill.manual": "critical",
    "kill.auto": "critical",
    "kill.executed": "critical",
    "kill.released": "important",
    "recon.mismatch": "critical",
    "auth.new_device": "critical",
    "deadman.register_failed": "critical",
    "deadman.pause_failed": "critical",
    "execution.unknown_outcome": "critical",
    "agent.down": "critical",
    "agent.recovered": "important",
    "liquidation.risk": "critical",
    "position.opened": "important",
    "position.closed": "important",
    "risk.rejected": "important",
    "intent.failed": "important",
    "fill": "info",
}


def _feed_name(feed: Any) -> str:
    return {"ws_private": "account (fills, orders)", "ws_public": "prices"}.get(
        str(feed), str(feed)
    )


# Conditions that are retried in a loop and stay true until someone fixes them: alert once,
# then at most once per window, so a push channel (ntfy) does not rate-limit us (HTTP 429).
KIND_DEDUPE_S: dict[str, float] = {
    "deadman.register_failed": 900,
    "close.failed": 1800,  # a reminder every half hour while the position is still open
}


class Channel(Protocol):
    async def send(self, a: Alert) -> str: ...


class Pinger(Protocol):
    async def ping(self, ok: bool, body: str = "") -> str: ...


def _num(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except ArithmeticError:
        return None


def _fmt(data: dict[str, Any]) -> str:
    skip = {"severity", "agent"}
    parts = []
    for k, v in data.items():
        if k in skip or v is None:
            continue
        s = v if isinstance(v, str) else jsonx.dumps(v, default=str).decode()
        parts.append(f"{k}: {s}")
    return "\n".join(parts)[:1500]


class AlertAgent:
    def __init__(
        self,
        pool: asyncpg.Pool,
        bus: RedisBus,
        *,
        mattermost: Channel,
        webpush: Channel,
        ntfy: Channel,
        healthchecks: Pinger,
        agent_down_s: float = 60,
        dedupe_s: float = 60,
        check_interval_s: float = 15,
        hc_interval_s: float = 60,
        health_interval_s: float = 5,
        price_alert_s: float = 5,
        daily_summary_utc: str = "",
        weekly_report_day: str = "",
        clock: Any = None,
        jarvis_wait_s: float = 0,
    ) -> None:
        self.pool, self.bus = pool, bus
        # alerts waiting for Jarvis's view: stream entry id -> (deadline, emit args)
        self.jarvis_wait_s = jarvis_wait_s
        self._held: dict[str, tuple[float, str, str, str, dict[str, Any], str, float | None]] = {}
        self.daily_summary_utc = daily_summary_utc
        self.weekly_report_day = weekly_report_day.strip().lower()[:3]
        self._clock = clock or (lambda: datetime.now(UTC))
        self.routes: dict[str, list[tuple[str, Channel]]] = {
            "info": [("mattermost", mattermost)],
            "important": [("mattermost", mattermost), ("webpush", webpush), ("ntfy", ntfy)],
            "critical": [
                ("mattermost", mattermost),
                ("webpush", webpush),
                ("ntfy", ntfy),
            ],
        }
        self.hc = healthchecks
        self.webpush = webpush
        self.pnl = Ticker()
        self.agent_down_s = agent_down_s
        self.dedupe_s = dedupe_s
        self.check_interval_s = check_interval_s
        self.hc_interval_s = hc_interval_s
        self.health_interval_s = health_interval_s
        self.price_alert_s = price_alert_s
        self.consumer = f"{socket.gethostname()}-{os.getpid()}"
        self._stop = asyncio.Event()
        self._recent: dict[str, float] = {}
        self._positions: dict[str, Decimal] = {}
        self._last_seen: dict[str, float] = {}  # agent -> monotonic time last healthy
        self._down: set[str] = set()
        self.stats: dict[str, int] = {"received": 0, "sent": 0, "suppressed": 0, "errors": 0}
        self.hc_status = ""

    def stop(self) -> None:
        self._stop.set()

    async def server_check(self, today: date | None = None) -> None:
        """Hourly: server renewal reminders (30 / 14 / 7 / 3 / 1 / 0 days, each sent once,
        remembered in alert_log) and a nearly full disk (critical, at most every 6 hours)."""
        today = today or self._clock().date()
        renewal = await self.pool.fetchval("SELECT renewal_date FROM server_info WHERE id = 1")
        if renewal is not None:
            left = (renewal - today).days
            due = [d for d in hoststats.RENEWAL_DAYS if left <= d]
            if due:
                step = min(due)
                key = f"{renewal}:{step}"
                if not await self.pool.fetchval(
                    "SELECT 1 FROM alert_log WHERE kind = 'server.renewal'"
                    " AND payload->>'key' = $1 LIMIT 1", key,
                ):  # fmt: skip
                    text = ("is due TODAY" if left == 0 else f"was due {-left} days ago"
                            if left < 0 else f"is due in {left} days")  # fmt: skip
                    await self.emit("server.renewal", f"Server renewal {text} ({renewal})",
                                    "Renew the VPS before it lapses: the platform stops with it.",
                                    {"key": key, "renewal_date": str(renewal), "days_left": left},
                                    severity="critical" if left <= 7 else "important",
                                    subject=key, dedupe_s=0)  # fmt: skip
        d = hoststats.disk()
        if d["used_pct"] >= hoststats.DISK_CRIT:
            await self.emit("server.disk", f"Disk {d['used_pct']:.0f}% full on the server",
                            f"{d['free_gb']} GB free of {d['total_gb']} GB.", d,
                            severity="critical", subject="disk", dedupe_s=6 * 3600)  # fmt: skip

    async def daily_summary(self) -> None:
        """Once a day after ALERT_DAILY_SUMMARY_UTC: the last 24 hours in a few lines. The
        alert log remembers it was sent, so a restart does not send it twice."""
        if not self.daily_summary_utc:
            return
        try:
            hh, mm = (int(x) for x in self.daily_summary_utc.split(":"))
        except ValueError:
            return
        now = self._clock()
        due = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if now < due:
            return
        sent = await self.pool.fetchval(
            "SELECT 1 FROM alert_log WHERE kind = 'summary.daily' AND ts >= $1 LIMIT 1", due
        )
        if sent:
            return
        title, body, payload = await build_summary(self.pool, now)
        await self.emit("summary.daily", title, body, payload, severity="important", dedupe_s=0)

    async def weekly_report(self) -> None:
        """Once a week (ALERT_WEEKLY_REPORT_DAY, at the daily summary's time): the last 7 days'
        performance. The alert log remembers it was sent, so a restart does not repeat it."""
        days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        if self.weekly_report_day not in days or not self.daily_summary_utc:
            return
        try:
            hh, mm = (int(x) for x in self.daily_summary_utc.split(":"))
        except ValueError:
            return
        now = self._clock()
        back = (now.weekday() - days.index(self.weekly_report_day)) % 7
        due = (now - timedelta(days=back)).replace(hour=hh, minute=mm, second=0, microsecond=0)
        if now < due:
            return
        sent = await self.pool.fetchval(
            "SELECT 1 FROM alert_log WHERE kind = 'summary.weekly' AND ts >= $1 LIMIT 1", due
        )
        if sent:
            return
        title, body, payload = await build_weekly(self.pool, now)
        await self.emit("summary.weekly", title, body, payload, severity="important", dedupe_s=0)

    async def bot_reports(self) -> None:
        """Auto-trading results table (engine/agents/alerts/botreport.py) at the daily summary
        time: the day every day, the week on the weekly report day, the month on the 1st.
        Only sent when there were closed bot trades; the alert log remembers what was sent."""
        if not self.daily_summary_utc:
            return
        try:
            hh, mm = (int(x) for x in self.daily_summary_utc.split(":"))
        except ValueError:
            return
        now = self._clock()
        days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
        today = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        due: dict[str, datetime] = {"day": today}
        if self.weekly_report_day in days:
            back = (now.weekday() - days.index(self.weekly_report_day)) % 7
            due["week"] = today - timedelta(days=back)
        due["month"] = today.replace(day=1)
        for period, at in due.items():
            if now < at or await self.pool.fetchval(
                "SELECT 1 FROM alert_log WHERE kind = 'bot.report' AND ts >= $1"
                " AND payload->>'period' = $2 LIMIT 1",
                at,
                period,
            ):
                continue
            title, body, payload = await build_bot_report(self.pool, period, at)
            if not payload["trades"]:
                continue
            await self.emit("bot.report", title, body, payload, severity="important",
                            subject=period, dedupe_s=0)  # fmt: skip

    async def pnl_ticker(self) -> int:
        """P&L on the locked phones that asked for it (pnlticker.py)."""
        send = getattr(self.webpush, "send_pnl", None)
        if send is None:
            return 0
        return await self.pnl.tick(self.pool, send)

    async def run(self) -> None:
        for s in STREAMS:
            await self.bus.ensure_group(s, GROUP)
        rows = await self.pool.fetch("SELECT symbol, size FROM positions")
        self._positions = {r["symbol"]: Decimal(r["size"]) for r in rows}
        tasks = [
            asyncio.create_task(self._consume(), name="alerts_consume"),
            asyncio.create_task(self._every(self.check_interval_s, self.check_agents)),
            asyncio.create_task(self._every(self.hc_interval_s, self.ping_healthchecks)),
            asyncio.create_task(self._every(self.health_interval_s, self._health)),
            asyncio.create_task(self._every(60, self.daily_summary)),
            asyncio.create_task(self._every(60, self.weekly_report)),
            asyncio.create_task(self._every(60, self.bot_reports)),
            asyncio.create_task(self._every(3600, self.server_check)),
            asyncio.create_task(self._every(self.price_alert_s, self.price_alerts)),
            asyncio.create_task(self._every(15, self.pnl_ticker)),
        ]
        log.info("alert agent started")
        await self._stop.wait()
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await self.release_held(force=True)  # never drop a held alert on a restart
        log.info("alert agent stopped")

    # ------------------------------------------------------------------ consume

    async def _consume(self) -> None:
        backoff = 0.5
        while not self._stop.is_set():
            try:
                entries = await self.bus.read_group(GROUP, self.consumer, STREAMS, block_ms=1000)
                for stream, entry_id, kind, data in entries:
                    try:
                        await self.handle(stream, kind, data, entry_id)
                    except Exception:
                        self.stats["errors"] += 1
                        log.exception("alert handling failed", extra={"kind": kind})
                    await self.bus.ack(stream, GROUP, entry_id)
                await self.release_held()
                backoff = 0.5
            except asyncio.CancelledError:
                raise
            except Exception:
                self.stats["errors"] += 1
                log.exception("alert consume loop error; retrying")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 10)

    async def handle(
        self, stream: str, kind: str, data: dict[str, Any], entry_id: str = ""
    ) -> None:
        self.stats["received"] += 1
        if stream == ALERTS and kind in ("jarvis.pass", "jarvis.answer"):
            held = self._held.pop(str(data.get("for_alert") or ""), None)
            if held is not None:
                _, k, title, body, payload, subject, dedupe = held
                if kind == "jarvis.answer":  # one message: the event, with Jarvis's view
                    payload = {**payload, "jarvis_task": data.get("task"),
                               "jarvis": str(data.get("note") or "")}  # fmt: skip
                await self.emit(k, title, body, payload, subject=subject, dedupe_s=dedupe)
                return
            if kind == "jarvis.pass":
                return  # nothing held (sent already): nothing to say
        if stream == ALERTS:
            # the publisher's own id AND the symbol: two bot trades on one symbol are two alerts
            who = "/".join(
                str(data[k]) for k in ("agent", "symbol", "strategy") if data.get(k)
            ) or (data.get("webhook") or data.get("by") or "")
            subject = f"{who}|{data.get('severity', '')}"
            text = signaltext.body(kind, data) or _fmt(data)
            args = (kind, self._title(kind, data), text, data, subject,
                    KIND_DEDUPE_S.get(kind))  # fmt: skip
            if self.jarvis_wait_s > 0 and entry_id and jarvis_triggers.comments_on(kind, data):
                self._held[entry_id] = (time.monotonic() + self.jarvis_wait_s, *args)
                return
            await self.emit(*args[:4], subject=subject, dedupe_s=args[5])
        elif stream == OUTCOMES:
            await self._outcome(data)
        elif stream == "acct.fills":
            await self._fill(data)
        elif stream == "acct.positions":
            await self._position(data)

    async def release_held(self, force: bool = False) -> None:
        """Send the held alerts whose wait for Jarvis is over, plain (all of them on a stop)."""
        now = time.monotonic()
        for eid in [e for e, h in self._held.items() if force or h[0] <= now]:
            _, k, title, body, payload, subject, dedupe = self._held.pop(eid)
            await self.emit(k, title, body, payload, subject=subject, dedupe_s=dedupe)

    @staticmethod
    def _title(kind: str, data: dict[str, Any]) -> str:
        if call := signaltext.headline(kind, data):
            return call  # BUY / SELL / WAIT first, the same words on every channel
        titles = {
            "kill.manual": f"KILL SWITCH activated by {data.get('by', '?')}",
            "kill.auto": "KILL SWITCH activated automatically",
            "kill.executed": "Kill executed: " + ("flat" if data.get("flat") else "NOT FLAT"),
            "kill.released": f"Kill switch released by {data.get('by', '?')}",
            "recon.mismatch": "Reconciliation mismatch with exchange",
            "auth.new_device": f"New device login: {data.get('user', '?')}",
            "deadman.register_failed": "Dead-man switch registration failed",
            "deadman.pause_failed": "Check your stop-losses: Delta may cancel open orders",
            "feed.down": f"Market data feed down: {_feed_name(data.get('feed'))}",
            "feed.recovered": f"Market data feed back: {_feed_name(data.get('feed'))}",
            "execution.unknown_outcome": "Order outcome unknown",
            "test": f"Test alert ({data.get('severity', 'info')})",
        }
        return titles.get(kind) or str(data.get("title") or kind)

    async def _outcome(self, d: dict[str, Any]) -> None:
        status = d.get("status")
        if status == "rejected":
            await self.emit(
                "risk.rejected",
                "Order rejected by risk",
                f"reason: {d.get('reason')}\nintent: {d.get('intent_id')}",
                d,
                subject=str(d.get("intent_id")),
            )
        elif status == "failed":
            await self.emit(
                "intent.failed",
                "Order failed at exchange",
                f"error: {d.get('error')}\nintent: {d.get('intent_id')}",
                d,
                subject=str(d.get("intent_id")),
            )

    async def _fill(self, d: dict[str, Any]) -> None:
        reason = d.get("reason")
        forced = reason in ("liquidation", "adl")
        await self.emit(
            "liquidation.fill" if forced else "fill",
            f"{'FORCED ' + str(reason).upper() + ' ' if forced else ''}Fill: {d.get('side')}"
            f" {d.get('size')} {d.get('symbol')} @ {d.get('price')}",
            f"role: {d.get('role')}\nposition after: {d.get('position_after')}",
            d,
            severity="critical" if forced else "info",
            subject=str(d.get("fill_id")),
        )

    async def _position(self, d: dict[str, Any]) -> None:
        sym = str(d.get("symbol"))
        size = _num(d.get("size")) or Decimal(0)
        prev = self._positions.get(sym, Decimal(0))
        self._positions[sym] = size
        if prev == 0 and size != 0:
            await self.emit(
                "position.opened",
                f"Position opened: {sym} {'long' if size > 0 else 'short'} {abs(size)}",
                f"entry: {d.get('entry_price')}\nliquidation: {d.get('liquidation_price')}",
                d,
                subject=f"{sym}:{size}",
            )
        elif prev != 0 and size == 0:
            await self.emit("position.closed", f"Position closed: {sym}", "", d, subject=sym)
        elif prev != 0 and (prev > 0) != (size > 0):
            await self.emit("position.opened", f"Position flipped: {sym} now {size}", "", d,
                            subject=f"{sym}:{size}")  # fmt: skip
        liq = _num(d.get("liquidation_price"))
        if size != 0 and liq:
            mark = await latest_mark(self.pool, sym, datetime.now(UTC))
            if mark is not None and mark.price:
                dist = abs(mark.price - liq) / mark.price * 100
                limit = (await LimitStore(self.pool).load(sym)).min_liq_distance_pct
                if dist < limit:
                    await self.emit(
                        "liquidation.risk",
                        f"LIQUIDATION RISK {sym}: {dist:.2f}% from liquidation",
                        f"mark: {mark.price}\nliquidation: {liq}\nsize: {size}",
                        d,
                        subject=sym,
                        dedupe_s=300,
                    )

    # ------------------------------------------------------------------ emit

    async def emit(
        self,
        kind: str,
        title: str,
        body: str,
        payload: dict[str, Any],
        *,
        severity: str | None = None,
        subject: str = "",
        dedupe_s: float | None = None,
    ) -> dict[str, str] | None:
        sev = severity or payload.get("severity") or DEFAULT_SEVERITY.get(kind, "important")
        if sev not in SEVERITIES:
            sev = "important"
        key = f"{kind}|{subject}"
        now = time.monotonic()
        window = self.dedupe_s if dedupe_s is None else dedupe_s
        self._recent = {k: t for k, t in self._recent.items() if now - t < 3600}
        last = self._recent.get(key)
        if last is not None and now - last < window:
            self.stats["suppressed"] += 1
            return None
        self._recent[key] = now
        alert = Alert(sev, kind, title, body, payload)
        results: dict[str, str] = {}
        routes = self.routes[sev]
        if await self._kept(kind, payload):  # a weaker trade idea: in the app only
            routes, results = [], alertroute.kept_note(payload)
        sent = await asyncio.gather(*(ch.send(alert) for _, ch in routes),
                                    return_exceptions=True)  # fmt: skip
        for (name, _), res in zip(routes, sent, strict=True):
            results[name] = res if isinstance(res, str) else f"error: {type(res).__name__}"
        if any(r == "sent" or r.startswith("sent ") for r in results.values()):
            self.stats["sent"] += 1
        if any(r.startswith("error") or "error:" in r for r in results.values()):
            log.warning("alert channel error", extra={"kind": kind, "channels": results})
        await self.pool.execute(
            "INSERT INTO alert_log (severity, kind, title, body, channels, payload)"
            " VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb)",
            sev,
            kind,
            title,
            body,
            jsonx.dumps(results).decode(),
            jsonx.dumps(payload, default=str).decode(),
        )
        log.info("alert", extra={"severity": sev, "kind": kind, "channels": results})
        return results

    async def _kept(self, kind: str, payload: dict[str, Any]) -> bool:
        """STRONG only alerts (alertroute.py); when it cannot tell, the alert goes out."""
        try:
            return await alertroute.kept(self.pool, kind, payload)
        except Exception:
            log.exception("strong-only check failed; sending", extra={"kind": kind})
            return False

    async def price_alerts(self) -> None:
        """Price alerts set on the chart: one notification each when the mark crosses it."""
        for f in await check_price_alerts(self.pool):
            arrow = "↑" if f.direction == "up" else "↓"
            await self.emit(
                "price_alert",
                f"{f.symbol} {arrow} {f.level}",
                f"{f.symbol} crossed {f.level} {'up' if f.direction == 'up' else 'down'}"
                f" (mark {f.price})." + (f" {f.note}" if f.note else ""),
                {
                    "id": f.id,
                    "symbol": f.symbol,
                    "level": str(f.level),
                    "mark": str(f.price),
                    "note": f.note,
                },
                severity="important",
                subject=str(f.id),
            )

    # ------------------------------------------------------------------ watchdogs

    async def check_agents(self) -> None:
        """An agent is watched once it has reported health; it is down if no report for
        agent_down_s. Agents never started (e.g. trading profile off) are not alerted."""
        now = time.monotonic()
        for name in WATCHED:
            h = await self.bus.health(name)
            if h is not None:
                self._last_seen[name] = now
                if name in self._down:
                    self._down.discard(name)
                    await self.emit("agent.recovered", f"Agent recovered: {name}", "",
                                    {"agent": name}, subject=name, dedupe_s=0)  # fmt: skip
                continue
            seen = self._last_seen.get(name)
            if seen is not None and now - seen >= self.agent_down_s and name not in self._down:
                self._down.add(name)
                await self.emit(
                    "agent.down",
                    f"AGENT DOWN: {name}",
                    f"no health report for {int(now - seen)} s",
                    {"agent": name},
                    subject=name,
                    dedupe_s=0,
                )

    async def ping_healthchecks(self) -> None:
        ok = not self._down
        body = "ok" if ok else "down: " + ", ".join(sorted(self._down))
        self.hc_status = await self.hc.ping(ok, body)

    def health(self) -> dict[str, Any]:
        return {
            "agent": AGENT,
            "ts": time.time(),
            "watching": sorted(self._last_seen),
            "down": sorted(self._down),
            **self.stats,
            "hc": self.hc_status,
        }

    async def _health(self) -> None:
        await self.bus.heartbeat(
            AGENT, self.health(), ttl_s=max(15, int(self.health_interval_s * 3))
        )

    async def _every(self, interval_s: float, fn: Any) -> None:
        while not self._stop.is_set():
            try:
                await fn()
            except asyncio.CancelledError:
                raise
            except Exception:
                self.stats["errors"] += 1
                log.exception("periodic task failed", extra={"task": fn.__name__})
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=interval_s)
            except TimeoutError:
                pass

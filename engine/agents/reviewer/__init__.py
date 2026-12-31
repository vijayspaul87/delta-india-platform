"""Reviewer agent: the "analyse" step of run -> analyse -> get better.

Every minute it looks for trades without a review and asks the AI analyst
(engine/analysis/tradereview.py) for one:
  - live trades (grouped from fills, the real account): when they open and when they close;
  - paper trades (bot_trades: the strategies): when they open and close.
Closed trades go first, then live, then the rest, within a daily cap
(AI_REVIEW_DAILY_LIMIT, the API bill). Reviews of live trades are also posted to
Mattermost. Once a day (AI_REVIEW_DIGEST_UTC) it writes the digest: what to change, from the
last 7 days of reviews and the market journal's scorecard.

Market journal (engine/analysis/marketjournal.py): every AI_CHECKIN_MINUTES (15) per symbol
(AI_CHECKIN_SYMBOLS) the analyst answers the same questions and makes one checkable call;
calls are graded when their window ends (no AI), within AI_CHECKIN_DAILY_LIMIT. Gold is
skipped while its market is shut. A change of view (bias) at medium / high confidence is
posted.

Once a week it checks the Claude models in use (engine/analysis/modelcheck.py): a report only.
Every morning at 06:00 IST it sends the morning verdict (engine/analysis/morning.py), no AI.

No Delta keys, read-only: it cannot place, change or cancel anything. Off without
ANTHROPIC_API_KEY.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import calm, modelcheck, morning
from engine.analysis import marketjournal as mj
from engine.analysis import tradereview as tr
from engine.common import claudecli, claudeusage, modelswitch
from engine.common.bus import RedisBus
from engine.common.config import Settings
from engine.common.trading.journal import group_trades
from engine.common.trading.products import gold_closed, product_info
from engine.common.trading.streams import ALERTS

log = logging.getLogger("reviewer")
AGENT = "reviewer"
BUSY_5H, BUSY_WEEK, BUSY_MINUTES = 70.0, 85.0, 30  # the check-ins slow down on a busy plan
PER_CYCLE = 4  # reviews per minute at most
RETRY_S = 1800  # after a failure, try the same trade again in 30 min
POSTED = ("live",)  # reviews posted to Mattermost (the rest: journal only)


class ReviewerAgent:
    def __init__(
        self, settings: Settings, pool: Any, bus: RedisBus, every_s: float = 60, client: Any = None
    ) -> None:
        self.s, self.pool, self.bus, self.every_s, self.client = (
            settings,
            pool,
            bus,
            every_s,
            client,
        )
        self.stats: dict[str, Any] = {
            "reviews": 0,
            "failed": 0,
            "digests": 0,
            "checkins": 0,
            "graded": 0,
        }
        self._stop = False

    @property
    def on(self) -> bool:
        return self.s.ai_review_enabled and bool(claudecli.ai_on(self.s) or self.client)

    async def used_today(self, now: datetime) -> int:
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return int(
            await self.pool.fetchval(
                "SELECT count(*) FROM trade_reviews WHERE created_by = $1 AND created_at >= $2"
                " AND phase IN ('open', 'close')",
                AGENT,
                day,
            )
        )

    async def _done(self, keys: list[str]) -> set[tuple[str, str]]:
        if not keys:
            return set()
        rows = await self.pool.fetch(
            "SELECT trade_key, phase FROM trade_reviews WHERE trade_key = ANY($1::text[])"
            " AND phase IN ('open', 'close')",
            keys,
        )
        return {(r["trade_key"], r["phase"]) for r in rows}

    async def _failed_recently(self, key: str, phase: str) -> bool:
        return bool(await self.bus.redis.exists(f"{self.bus.prefix}reviewer:fail:{key}:{phase}"))

    # ---- what needs a review
    async def todo(self, now: datetime) -> list[tuple[int, str, dict[str, Any]]]:
        """(priority, phase, facts), lowest priority first."""
        out: list[tuple[int, str, dict[str, Any]]] = []
        # live trades from fills (the real account)
        fills = await self.pool.fetch(
            "SELECT fill_id, order_id, client_order_id, origin, symbol, side, size, price, role,"
            " reason, ts FROM fills WHERE ts > $1 ORDER BY ts, fill_id LIMIT 5000",
            now - timedelta(days=3),
        )
        trades = group_trades([dict(r) for r in fills])
        done = await self._done([t.key for t in trades])
        for t in trades:
            phase = "close" if t.closed else "open"
            if (t.key, phase) in done or (not t.closed and t.opened_at < now - timedelta(days=1)):
                continue
            prod = await product_info(self.pool, t.symbol)
            hi, lo = await tr._path(self.pool, t.symbol, t.opened_at, t.closed_at)
            f = tr.live_facts(t, prod, hi, lo)
            f |= await tr.live_brackets(self.pool, f, prod.get("cv"))
            out.append((0 if t.closed else 2, phase, f))
        # paper trades: the strategies (live bot trades are covered by the fills)
        rows = await self.pool.fetch(
            "SELECT * FROM bot_trades_shown WHERE mode = 'paper' AND filled_at IS NOT NULL"
            " AND result IS DISTINCT FROM 'refused' AND result IS DISTINCT FROM 'cancelled'"
            " AND (closed_at > $1 OR (closed_at IS NULL AND coalesce(filled_at, opened_at) > $2))"
            " ORDER BY coalesce(closed_at, opened_at) DESC LIMIT 400",
            now - timedelta(days=2),
            now - timedelta(days=1),
        )
        done = await self._done([f"paper:{r['id']}" for r in rows])
        for r in rows:
            phase = "close" if r["closed_at"] else "open"
            if (f"paper:{r['id']}", phase) in done:
                continue
            prio = 3 if phase == "close" else 5
            out.append((prio, phase, await tr.bot_facts(self.pool, r)))
        out.sort(key=lambda x: x[0])
        return out

    # ---- one review
    async def review_one(self, phase: str, facts: dict[str, Any]) -> tr.Review | None:
        key = facts["key"]
        try:
            rv = await tr.review_trade(self.s, self.pool, facts, phase, client=self.client)
        except tr.ReviewError as e:
            self.stats["failed"] += 1
            log.warning("review %s %s failed: %s", key, phase, e)
            await self.bus.redis.set(
                f"{self.bus.prefix}reviewer:fail:{key}:{phase}", str(e), ex=RETRY_S
            )
            return None
        await tr.save(self.pool, facts, phase, rv)
        self.stats["reviews"] += 1
        kind = "live" if facts["mode"] == "live" else facts.get("strategy")
        if kind in POSTED:
            what = "opened" if phase == "open" else "closed"
            r = f", {float(facts['r']):+.2f}R" if facts.get("r") is not None else ""
            await self.bus.publish_json(
                ALERTS,
                "trade.review",
                {
                    "severity": "info",
                    "agent": f"reviewer:{key}:{phase}",
                    "title": f"REVIEW {facts['symbol']} {str(facts['side']).upper()} {what}"
                    f" ({kind}{r}): {rv.grade}. {rv.verdict}",
                    "note": f"Improve: {rv.improve}",
                    "symbol": facts["symbol"],
                    "trade_key": key,
                    "grade": rv.grade,
                },
            )
        return rv

    async def cycle(self, now: datetime | None = None) -> int:
        now = now or datetime.now(UTC)
        left = self.s.ai_review_daily_limit - await self.used_today(now)
        n = 0
        for _prio, phase, facts in await self.todo(now):
            if n >= min(PER_CYCLE, left):
                break
            if await self._failed_recently(facts["key"], phase):
                continue
            if await self.review_one(phase, facts):
                n += 1
        self.stats["graded"] += await mj.grade_due(self.pool, now)
        await self.convictions(now)
        await modelswitch.announce(self.pool, self.bus)  # smaller-model switches, once
        await self.checkins(now)
        await self.maybe_digest(now)
        return n

    # ---- market journal
    def checkin_symbols(self) -> list[str]:
        return [s.strip().upper() for s in self.s.ai_checkin_symbols.split(",") if s.strip()]

    async def checkins(self, now: datetime) -> list[Any]:
        """One check-in per symbol when its last one is AI_CHECKIN_MINUTES old."""
        if not self.s.ai_checkin_enabled:
            return []
        day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        left = self.s.ai_checkin_daily_limit - int(
            await self.pool.fetchval(
                "SELECT count(*) FROM market_checkins WHERE created_by = $1 AND created_at >= $2",
                AGENT,
                day,
            )
        )
        done = []
        minutes = await self.checkin_minutes()
        for sym in self.checkin_symbols():
            if left <= 0:
                break
            if sym.startswith("XAU") and gold_closed(now):
                continue
            last = await self.pool.fetchrow(
                "SELECT created_at, bias FROM market_checkins WHERE symbol = $1"
                " ORDER BY created_at DESC LIMIT 1",
                sym,
            )
            due = timedelta(minutes=minutes) - timedelta(seconds=30)
            if last is not None and now - last["created_at"] < due:
                continue
            fail = f"{self.bus.prefix}reviewer:checkin-fail:{sym}"
            if await self.bus.redis.exists(fail):
                continue
            try:
                got = await mj.ask(self.s, self.pool, sym, now, client=self.client)
            except tr.ReviewError as e:
                self.stats["failed"] += 1
                log.warning("check-in %s failed: %s", sym, e)
                await self.bus.redis.set(fail, str(e), ex=600)
                continue
            if got is None:
                continue
            f, c = got
            r = await mj.save(self.pool, f, c)
            try:  # a BUY / SELL by the strategy of the week goes to the phone (graded)
                if await mj.send_signal(self.pool, self.bus, f, c, int(r["id"]), ALERTS):
                    self.stats["signals"] = self.stats.get("signals", 0) + 1
            except Exception:
                log.exception("claude signal failed")
            left -= 1
            self.stats["checkins"] += 1
            done.append(r)
            if last is not None and last["bias"] != c.bias and c.confidence != "low":
                await self.bus.publish_json(
                    ALERTS,
                    "market.checkin",
                    {
                        "severity": "info",
                        "agent": f"reviewer:checkin:{sym}:{r['id']}",
                        "title": f"MARKET {sym}: view now {c.bias.upper()} ({c.confidence},"
                        f" was {last['bias']}): {c.headline}",
                        "note": f"Target {c.target:g}, invalid {c.invalid:g}, {c.horizon_min} min."
                        f" Watch: {c.watch}",
                        "symbol": sym,
                    },
                )
        return done

    async def convictions(self, now: datetime) -> list[Any]:
        """Every 10 minutes: the conviction score for both sides of each symbol (conviction.py).
        A STRONG one is reviewed by Claude before it goes to the phone, when the AI is on."""
        from engine.analysis import conviction, secondchance, trendturn
        from engine.analysis.trend import load_report

        if not await self.bus.redis.set(
            f"{self.bus.prefix}reviewer:conviction:{now:%Y%m%d%H}{now.minute // 10}",
            "1",
            nx=True,
            ex=900,
        ):  # fmt: skip
            return []
        await trendturn.check(self.pool, self.bus, self.checkin_symbols(), ALERTS, now)
        await secondchance.check(self.pool, self.bus, self.checkin_symbols(), ALERTS, now)
        reports = {}
        for sym in self.checkin_symbols():
            try:
                rep = await load_report(self.pool, sym)
            except Exception:
                log.exception("conviction report failed: %s", sym)
                continue
            if rep is not None:
                reports[sym] = rep

        async def ask(c: conviction.Conviction, market: str) -> tuple[str, str]:
            return await conviction.ask_claude(self.s, self.pool, c, market, client=self.client)

        return await conviction.run(
            self.pool, self.bus, reports, ALERTS, reviewer=ask if self.on else None
        )

    async def checkin_minutes(self) -> int:
        """AI_CHECKIN_MINUTES while the Claude plan has room; every BUSY_MINUTES while the
        5-hour window is over BUSY_5H % or a weekly one over BUSY_WEEK % (the owner's own chats
        and Jarvis come first)."""
        u = await claudeusage.read(self.bus.redis)
        for w in u.get("windows") or []:
            name, used = str(w.get("name", "")), float(w.get("used") or 0)
            if (name == "5h" and used >= BUSY_5H) or (
                name.startswith("week") and used >= BUSY_WEEK
            ):
                return max(self.s.ai_checkin_minutes, BUSY_MINUTES)
        return self.s.ai_checkin_minutes

    async def maybe_digest(self, now: datetime) -> dict[str, Any] | None:
        at = self.s.ai_review_digest_utc.strip()
        if not at or now.strftime("%H:%M") < at:
            return None
        flag = f"{self.bus.prefix}reviewer:digest:{now:%Y-%m-%d}"
        if not await self.bus.redis.set(flag, "1", nx=True, ex=2 * 86400):
            return None
        try:
            d = await tr.digest(self.s, self.pool, 7, client=self.client)
        except tr.ReviewError as e:
            log.warning("digest failed: %s", e)
            await self.bus.redis.delete(flag)  # try again next minute
            return None
        if d is None:
            return None
        self.stats["digests"] += 1
        await self.bus.publish_json(
            ALERTS,
            "trade.digest",
            {
                "severity": "info",
                "agent": f"reviewer:digest:{now:%Y-%m-%d}",
                "title": f"WHAT TO IMPROVE (last 7 days, {d['tally']['trades']} reviewed trades)",
                "note": d["text"],
            },
        )
        return d

    async def maybe_modelcheck(self, now: datetime) -> dict[str, Any] | None:
        """The weekly model check (engine/analysis/modelcheck.py), once a week, also after a
        restart. A report only. When the model list cannot be read: again in an hour."""
        if not claudecli.ai_on(self.s) or not await modelcheck.due(self.pool, now):
            return None
        if not await self.bus.redis.set(f"{self.bus.prefix}reviewer:models", "1", nx=True, ex=3600):
            return None
        return await modelcheck.weekly(self.pool, self.bus, self.s)

    async def maybe_history(self, now: datetime) -> int:
        """Once a day the hourly prices the calm-month rule looks back on (engine/analysis/calm.py);
        when nothing could be loaded: again in an hour. No AI."""
        flag = f"{self.bus.prefix}reviewer:calm-history"
        if not await self.bus.redis.set(flag, "1", nx=True, ex=3600):
            return 0
        n = await calm.fill(self.s, self.pool, self.checkin_symbols(), now)
        if n:
            await self.bus.redis.expire(flag, 86400)
        return n

    async def run(self) -> None:
        if not self.on:
            log.warning("AI trade reviews are off (no ANTHROPIC_API_KEY or AI_REVIEW_ENABLED=0)")
        while not self._stop:
            try:  # before the alerts: they say whether the month is calm
                await self.maybe_history(datetime.now(UTC))
            except Exception:
                self.stats["errors"] = self.stats.get("errors", 0) + 1
                log.exception("calm-month history failed")
            if self.on:
                try:
                    await self.cycle()
                except Exception:
                    self.stats["errors"] = self.stats.get("errors", 0) + 1
                    log.exception("reviewer cycle failed")
            else:
                try:  # no subscription / key: the alerts that need no AI keep firing
                    await self.convictions(datetime.now(UTC))
                except Exception:
                    self.stats["errors"] = self.stats.get("errors", 0) + 1
                    log.exception("conviction failed")
            try:
                await self.maybe_modelcheck(datetime.now(UTC))
            except Exception:
                self.stats["errors"] = self.stats.get("errors", 0) + 1
                log.exception("model check failed")
            try:  # the challenge card at 06:00 IST: rules only, so also without AI
                await morning.daily(self.pool, self.bus)
            except Exception:
                self.stats["errors"] = self.stats.get("errors", 0) + 1
                log.exception("morning verdict failed")
            await self.bus.heartbeat(
                AGENT,
                {"agent": AGENT, "ts": time.time(), "on": self.on, **self.stats},
                ttl_s=int(self.every_s * 3),
            )
            await asyncio.sleep(self.every_s)

    def stop(self) -> None:
        self._stop = True

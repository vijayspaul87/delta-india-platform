"""Setups agent: posts short-term entry setups (engine/analysis/entry.py) to Mattermost.

Read-only: it never places orders. Each tradable setup (long or short, only with the 1h / 4h
trend) goes to the ALERTS stream with signed Place order / Skip buttons; pressing Place order
asks for the authenticator code in Mattermost and only then does the API submit the order
(Risk -> Execution). At most SETUPS_PER_HOUR posts, one per symbol and side per 20 minutes.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from engine.agents.setups.bot import (
    IDEA_BE_R,
    Bot,
    bot_size,
    capped_risk,
    far_target,
    open_paper_trade,
)
from engine.agents.setups.monitor import TradeMonitor
from engine.analysis import (
    alertlearn,
    challenge,
    confirm,
    evolve,
    ideadesk,
    ideareplay,
    keylevels,
    scoreboard,
    stopalert,
    verdict,
    widestop,
)
from engine.analysis.entry import VALID_S, Setup, load_params, load_setup
from engine.analysis.entrytags import tag_new
from engine.analysis.obsignals import ob_signals
from engine.analysis.trend import load_report
from engine.common.bus import RedisBus
from engine.common.mmactions import action_key, button, sign
from engine.common.trading.edge import check_edges
from engine.common.trading.entryguard import entry_block, resolve_blocks
from engine.common.trading.limits import LimitStore, live_environment
from engine.common.trading.streams import ALERTS
from engine.strategies.registry import (
    CALM_STRATEGY,
    CONVICTION_STRATEGY,
    WIDE_STRATEGY,
)
from engine.strategies.ta import bucket_start

CONVICTION_FRESH_S = 180  # a STRONG alert older than this is not paper-traded at its price
LEVELS_EVERY_S = 3600  # how often the age of the key levels is looked at (rebuilt daily)
LEVEL_SYMBOLS = ("BTCUSD", "XAUTUSD")
RESOLVE_EVERY_S = 600  # how often blocked signals are scored (entry_blocks)
EDGE_EVERY_S = 3600  # how often the edge-fading guard looks (engine/common/trading/edge.py)
log = logging.getLogger("setups")
AGENT = "setups"
SAME_SIDE_S = 20 * 60


async def setup_buttons(bus: RedisBus, s: Setup, action_url: str) -> list[dict[str, Any]]:
    key = await action_key(bus)
    d = s.to_dict()
    return [
        button("Place order", action_url, sign(key, {"a": "place", "setup": d}, VALID_S), "good"),
        button("Skip", action_url, sign(key, {"a": "skip", "id": d["id"]}, VALID_S)),
    ]


def is_strong(s: dict[str, Any], signals: list[dict[str, Any]]) -> bool:
    """A PROBABLE buy or sell (the best confluence ideas): 8 of 8, or 7 of 8 with an OB idea or a
    retest on the same side within 2 hours."""
    if (s.get("score") or 0) >= 8:
        return True
    if (s.get("score") or 0) < 7:
        return False
    return any(
        o is not s
        and o.get("status", "idea") in ("idea", "retest")
        and o["side"] == s["side"]
        and abs(int(o["close_time"]) - int(s["close_time"])) <= 7200
        for o in signals
    )


BAR_WAIT_S = 300  # how long a pass waits for the 1m candles that close a bar


def bar_seen(res: dict[str, Any], bucket: int, minutes: int, now: float) -> bool:
    """True once a read holds the candle that closed just before the bar starting at epoch
    second `bucket` began (bars count from midnight UTC, as the signals do). The readers
    drop the forming 1m candle, so on the first pass after a bar's close that bar is often not
    there yet: the pass is repeated (each signal still goes out once) instead of finding the
    signal a whole bar late. No candles at all, or `BAR_WAIT_S` gone by: nothing to wait for."""
    last = res.get("last_bar")
    return last is None or last >= bucket_start(bucket - 1, minutes) or now - bucket > BAR_WAIT_S


SAME_S = 3600  # a signal like one sent this recently (same symbol, side, price) is not resent
SAME_PCT = 0.3  # "same price": entries this close (%)
# which signal speaks for a candle when several say the same thing
RANK = {"confluence": 7, "retest": 6, "frvp": 5, "idea": 4, "reversal": 3, "failed": 2,
        "filtered": 1}  # fmt: skip
REASON = {"confluence": "30m confluence", "retest": "retest held", "frvp": "FRVP POC retest",
          "idea": "OB zone rejection", "reversal": "possible trend reversal",
          "failed": "failed reversal", "filtered": "near miss"}  # fmt: skip


def _rank(s: dict[str, Any]) -> tuple[int, float]:
    return RANK.get(s.get("status", "idea"), 0), float(s.get("score") or 0)


def _reason(s: dict[str, Any]) -> str:
    return f"{REASON.get(s.get('status', 'idea'), s.get('status'))} at {s['entry']:,.1f}"


@dataclass
class SetupsAgent:
    pool: Any
    bus: RedisBus
    symbols: list[str]
    action_url: str
    per_hour: int = 4
    every_s: float = 60
    stats: dict[str, Any] = field(
        default_factory=lambda: {
            "cycles": 0,
            "posted": 0,
            "ready": 0,
            "wait": 0,
            "no_trade": 0,
            "skip": 0,
            "errors": 0,
        }
    )
    ob_symbols: list[str] = field(default_factory=list)  # OB signal alerts (manual ideas)
    ob_minutes: int = 0  # their candle size; 0 = off
    _ob_bucket: int = 0
    _desk_seen: dict[int, int] = field(default_factory=dict)  # Claude's idea -> last candle
    _resolved: float = 0.0
    _levels: float = 0.0
    _edged: float = 0.0
    _tuning: Any = None  # the background task of the weekly tune-up or the paper tuner
    _posted: list[float] = field(default_factory=list)
    _last: dict[str, float] = field(default_factory=dict)
    _stop: bool = False
    bot: Bot | None = None
    monitor: TradeMonitor | None = None

    async def check(self, symbol: str) -> Setup | None:
        s, size = await load_setup(self.pool, symbol)
        self.stats[s.status] = self.stats.get(s.status, 0) + 1
        if not s.tradable:
            return None
        now = time.time()
        self._posted = [t for t in self._posted if now - t < 3600]
        side_key = f"{symbol}:{s.side}"
        if len(self._posted) >= self.per_hour or now - self._last.get(side_key, 0) < SAME_SIDE_S:
            return None
        self._posted.append(now)
        self._last[side_key] = now
        self.stats["posted"] += 1
        await self.bus.publish_json(
            ALERTS,
            "setup",
            {
                "severity": "info",
                "agent": f"setup:{s.id}",
                "title": f"{s.status.upper()} {'long' if s.side == 'buy' else 'short'} {symbol}",
                "setup": s.to_dict(),
                "size": size,
                "live": live_environment(),
                "mm_actions": await setup_buttons(self.bus, s, self.action_url),
            },
        )
        return s

    async def ob_signal_alerts(self, now: float | None = None) -> int:
        """Once per closed `ob_minutes` candle: a new OB zones signal on it becomes an alert
        with entry, stop and 2R / 4R targets (an idea for a manual order; nothing is placed).
        Each signal once (alert_log), also across restarts."""
        if not self.ob_minutes or not self.ob_symbols:
            return 0
        now = now or time.time()
        bucket = bucket_start(int(now), self.ob_minutes)
        if bucket == self._ob_bucket:
            return 0
        sent = 0
        ready = True
        try:  # last calls whose window is over: graded on candles (engine/analysis/verdict.py)
            graded = await verdict.grade(self.pool)
            record = await verdict.scorecard(self.pool)
            learned = await alertlearn.guard(self.pool)
            for g in graded:  # each alert rated afterwards: passed / failed and why
                if g["outcome"] == "no_data":
                    continue
                res_, rtitle, reason = verdict.result(g)
                await self.bus.publish_json(
                    ALERTS,
                    "signal.result",
                    {
                        "severity": "info",
                        "agent": f"verdict:{g['id']}",
                        "id": f"result:{g['source']}:{g['alert_id']}",
                        "title": rtitle,
                        "result": res_,
                        "reason": reason,
                        "alert_title": g["title"],
                        "symbol": g["symbol"],
                        "record": verdict.record_line(record, g["source"], g["call"]),
                    },
                )
            await challenge.duels(self.pool, self.bus)  # your trades vs the app's calls
        except Exception:
            log.exception("grading the alerts' calls")
            record, learned = [], alertlearn.Guard()
        for sym in self.ob_symbols:
            # a day back: a missed idea's retest comes up to 24 h after it (only fresh ones
            # are sent, below)
            res = await ob_signals(self.pool, sym, self.ob_minutes, days=1.05, now=now)
            # one alert per symbol and side: when several signals on the same candle say the
            # same thing, the strongest is sent and lists the others ("Also seen")
            fresh = [
                x
                for x in res["signals"]
                if now - x["close_time"] <= 2 * self.ob_minutes * 60
                and x.get("status", "idea") != "break"
            ]
            best: dict[str, Any] = {}
            for x in fresh:
                b = best.get(x["side"])
                if b is None or _rank(x) > _rank(b):
                    best[x["side"]] = x
            also = {
                side: [_reason(x) for x in fresh if x["side"] == side and x is not b]
                for side, b in best.items()
            }
            report: Any = None
            if res["signals"]:
                try:
                    report = await load_report(self.pool, sym)
                except Exception:
                    log.exception("trend report for %s", sym)
            ready = ready and bar_seen(res, bucket, self.ob_minutes, now)
            for s in res["signals"]:
                if now - s["close_time"] > 2 * self.ob_minutes * 60:
                    continue  # only fresh signals
                status = s.get("status", "idea")
                rev = status == "reversal"  # a 30m change of character
                retest = status == "retest"  # a missed idea's level retested and held
                brk = status == "break"  # a zone closed through: it flips
                failed = status == "failed"  # a reversal's level gave way: false break
                # info level (no phone push): skipped by the strategy, reversals, breaks
                near = status in ("filtered", "reversal", "break")
                kind = {
                    "retest": "signal.retest",
                    "reversal": "signal.reversal",
                    "filtered": "signal.near",
                    "break": "signal.zone",
                    "failed": "signal.failed",
                    "confluence": "signal.confluence",
                    "frvp": "signal.frvp",
                }.get(status, "signal.ob")
                conf = status == "confluence"
                fr = status == "frvp"  # a retest of the FRVP 1 POC
                sid = f"{sym}:{self.ob_minutes}:{s['time']}"
                if await self.pool.fetchval(
                    "SELECT 1 FROM alert_log WHERE kind = $2 AND payload->>'id' = $1",
                    sid,
                    kind,
                ):
                    continue
                long = s["side"] == "buy"
                tag = ("BUY" if long else "SELL") + ("? near miss" if near else " idea")
                title = f"{tag} {sym} ({self.ob_minutes}m OB zones): rejected at {s['entry']:,.1f}"
                strong = conf and is_strong(s, res["signals"])
                if conf:
                    title = (
                        f"{'PROBABLE ' if strong else ''}{'BUY' if long else 'SELL'}"
                        f"{'' if strong else ' idea'} {sym}"
                        f" (30m confluence {s.get('score')}/{s.get('max')}):"
                        f" {s['entry']:,.1f}"
                    )
                elif fr:
                    title = (
                        f"FRVP POC {'BUY' if long else 'SELL'} {sym}: retest of the POC"
                        f" {s.get('level', 0):,.1f} held at {s['entry']:,.1f}"
                    )
                elif brk:
                    kind_z = s.get("zone_kind", "zone")
                    title = (
                        f"Zone broken {sym}: {kind_z} closed through at {s['entry']:,.1f},"
                        f" now {'demand' if long else 'supply'}"
                    )
                elif failed:
                    title = (
                        f"Reversal failed {sym} (30m): {'BUY' if long else 'SELL'} idea at"
                        f" {s['entry']:,.1f} (false break, the trend goes on)"
                    )
                elif retest:
                    title = (
                        f"RETEST {'BUY' if long else 'SELL'} {sym}: held at"
                        f" {s['entry']:,.1f} (after the {s.get('after', 'missed idea')})"
                    )
                elif rev:
                    title = (
                        f"Trend reversal {'UP' if long else 'DOWN'}? {sym} (30m):"
                        f" {'BUY' if long else 'SELL'} idea at {s['entry']:,.1f}"
                    )
                # the clear call: BUY / SELL / WAIT from the timeframes (not for a broken
                # zone: that is news about a level, not an entry)
                v = None if brk else verdict.make(report, s["side"])
                if v:
                    if why := learned.why(kind, sym, s["side"], v):
                        v = verdict.hold(v, why)
                    title = verdict.title_prefix(v) + title
                merged = None
                lead = id(best.get(s["side"])) == id(s)  # the one that speaks for the candle
                if not brk:
                    if not lead:
                        merged = "a stronger signal on the same candle says the same"
                    elif await self._said_lately(
                        sym, s["side"], s["entry"], sent=bool(strong and v and v["call"] != "WAIT")
                    ):
                        merged = "the same call went out within the hour"
                if merged:  # not sent again; marked so it is never sent later either
                    await self.pool.execute(
                        "INSERT INTO alert_log (severity, kind, title, body, channels, payload)"
                        " VALUES ('info', $1, $2, $3, '{\"mattermost\": \"merged\"}'::jsonb,"
                        " jsonb_build_object('id', $4::text, 'symbol', $5::text, 'side',"
                        " $6::text, 'entry', $7::float8, 'merged', $3::text))",
                        kind,
                        title,
                        merged,
                        sid,
                        sym,
                        s["side"],
                        float(s["entry"]),
                    )
                    if status == "confluence":
                        await self._paper_wide(sym, s)
                    continue
                await self.bus.publish_json(
                    ALERTS,
                    kind,
                    {
                        "severity": "info" if near else "important",
                        "agent": f"obsignal:{sid}",
                        "id": sid,
                        "title": title,
                        "verdict": v,
                        "also": also.get(s["side"]) if lead else None,
                        "verdict_card": verdict.card(
                            v, verdict.record_line(record, kind, v["call"])
                        )
                        if v
                        else None,
                        "zone": s.get("zone"),
                        "level": s.get("level"),
                        "why": s.get("why"),
                        "value_area_then": s.get("value_area_then"),
                        "symbol": sym,
                        "side": s["side"],
                        "entry": s["entry"],
                        "stop": s["stop"],
                        "target_2r": s["target_2r"],
                        "target_4r": s["target_4r"],
                        "risk_points": s["risk_points"],
                        "trend": res["trend"],
                        "value_area": res["value_area"],
                        "after": s.get("after"),
                        "zone_kind": s.get("zone_kind"),
                        "checklist": s.get("checklist"),
                        "strong": strong,
                        "score": s.get("score"),
                        "max": s.get("max"),
                        # the guide's row for this case: what it means, what to do
                        "guide": s.get("guide"),
                        "note": (
                            "Confluence of the chart's indicators: an idea for a manual order,"
                            " not a strategy signal. Your call, your risk. Not placed by the bot."
                            if conf
                            else "A retest of the FRVP 1 POC (volume profile of the last big"
                            " swing) with the 4h trend: an idea for a manual order."
                            " Your call, your risk. Not placed by the bot."
                            if fr
                            else "A zone price closed through flips: wait for the retest (an alert"
                            " follows if it comes). Not a strategy signal; not placed by the bot."
                            if brk
                            else "A false break: the old trend goes on. Not a strategy signal:"
                            " your call, your risk. Not placed by the bot."
                            if failed
                            else "Retest confirmed: price came back to the level and held. Stronger"
                            " than the first touch, still not a strategy signal: your call, your"
                            " risk. Not placed by the bot."
                            if retest
                            else "Enter at your own risk: a possible trend reversal, not a strategy"
                            " signal. Reversals fail often: wait for a retest, keep the stop."
                            " Not placed by the bot."
                            if rev
                            else "Enter at your own risk: not a strategy signal (the strategy"
                            " skipped it). Not placed by the bot."
                            if near
                            else "Manual idea from the OB zones rules: not placed by the bot."
                        ),
                    },
                )
                if v:  # kept and graded later: the cards' track record and Jarvis's
                    try:
                        await verdict.save(self.pool, kind, sid, sym, v, s["entry"], s["stop"],
                                           s["target_2r"], title)  # fmt: skip
                    except Exception:
                        log.exception("saving the call for %s", sid)
                if conf:  # paper-traded as Confluence with room; the other types are alerts only
                    await self._paper_wide(sym, s)
                sent += 1
        if ready:
            self._ob_bucket = bucket
        return sent

    async def _maybe_tuneup(self, now: datetime) -> None:
        """The weekly tune-up (engine/analysis/tuneup.py), in the background: the backtests take
        minutes and the alerts must not wait. Once a week, also after a restart."""
        from engine.analysis import tuneup

        if self._tuning is not None and not self._tuning.done():
            return
        if now.weekday() != tuneup.WEEKDAY or (now.hour, now.minute) < tuneup.AT_UTC:
            return
        if await self.pool.fetchval(
            "SELECT 1 FROM strategy_tuneups WHERE ts > now() - interval '6 days' LIMIT 1"
        ):
            return

        async def go() -> None:
            try:
                await tuneup.weekly(self.pool, self.bus)
            except Exception:
                self.stats["errors"] += 1
                log.exception("weekly tune-up failed")

        self._tuning = asyncio.create_task(go())

    async def _maybe_papertune(self, now: datetime) -> None:
        """The daily paper tuner (engine/analysis/papertuner.py), in the background and never at
        the same time as the weekly tune-up. Paper settings only."""
        from engine.analysis import papertuner

        if self._tuning is not None and not self._tuning.done():
            return
        if (now.hour, now.minute) < papertuner.AT_UTC:
            return
        if await self.pool.fetchval("SELECT 1 FROM paper_tuning_runs WHERE day = $1", now.date()):
            return

        async def go() -> None:
            try:
                await papertuner.daily(self.pool, now, self.bus)
            except Exception:
                self.stats["errors"] += 1
                log.exception("paper tuner failed")

        self._tuning = asyncio.create_task(go())

    async def _said_lately(self, sym: str, side: str, entry: float, sent: bool = False) -> bool:
        """A signal alert for the same symbol and side, entry within SAME_PCT, sent in the last
        SAME_S: a new one would say the same thing again. `sent`: only one that left the app
        counts, so a weaker idea kept there never silences a PROBABLE (alertroute.py)."""
        return bool(
            await self.pool.fetchval(
                "SELECT 1 FROM alert_log WHERE kind LIKE 'signal.%' AND kind <> 'signal.zone'"
                " AND ts > now() - make_interval(secs => $4) AND payload->>'symbol' = $1"
                " AND payload->>'side' = $2 AND coalesce(channels->>'mattermost', '') <> 'merged'"
                " AND abs((payload->>'entry')::float8 - $3) <= $3 * $5 / 100"
                " AND NOT ($6 AND channels ? 'app') LIMIT 1",
                sym,
                side,
                float(entry),
                float(SAME_S),
                SAME_PCT,
                sent,
            )
        )

    async def conviction_paper(self) -> int:
        """STRONG alerts (saved by the reviewer agent) as paper trades of the `conviction`
        strategy: each once, at the alert's price, only while it is fresh. Alerts Claude held
        back are not traded. Returns how many were opened."""
        opened = 0
        for r in await self.pool.fetch(
            "SELECT symbol, idea_side, entry::float8 AS entry, stop::float8 AS stop,"
            " target::float8 AS target, exits, extract(epoch FROM created_at)::bigint AS at"
            " FROM market_calls m WHERE source = 'signal.strong' AND confidence = 'high'"
            " AND created_at > now() - make_interval(secs => $1)"
            " AND coalesce(review, '') NOT LIKE 'hold:%' AND NOT EXISTS (SELECT 1"
            " FROM bot_trades WHERE setup_id ="
            " $2 || ':' || m.symbol || ':' || extract(epoch FROM m.created_at)::bigint)"
            " ORDER BY created_at",
            float(CONVICTION_FRESH_S), CONVICTION_STRATEGY,
        ):  # fmt: skip
            s = {"side": r["idea_side"], "entry": r["entry"], "stop": r["stop"],
                 "target_2r": r["target"], "time": r["at"]}  # fmt: skip
            ex = json.loads(r["exits"]) if isinstance(r["exits"], str) else r["exits"]
            if await self._paper_idea(CONVICTION_STRATEGY, r["symbol"], s, ex):
                opened += 1
        return opened

    async def calm_paper(self) -> int:
        """Every STRONG idea of a calm month as a paper trade of `conviction_calm`, one open per
        symbol: from the ideas and not from the alerts, because that is what was tested
        (docs/strategies/calm_month.md). How many were opened."""
        opened = 0
        for r in await self.pool.fetch(
            "SELECT symbol, side, entry, exits, extract(epoch FROM at)::bigint AS at"
            " FROM exit_ideas e WHERE strategy = $2 AND calm"
            " AND at > now() - make_interval(secs => $1) AND NOT EXISTS (SELECT 1"
            " FROM bot_trades WHERE setup_id ="
            " $3 || ':' || e.symbol || ':' || extract(epoch FROM e.at)::bigint) ORDER BY at",
            float(CONVICTION_FRESH_S), CONVICTION_STRATEGY, CALM_STRATEGY,
        ):  # fmt: skip
            ex = json.loads(r["exits"]) if isinstance(r["exits"], str) else r["exits"]
            far = far_target(r["side"], Decimal(str(r["entry"])))
            s = {"side": r["side"], "entry": r["entry"], "stop": float(ex["stop0"]),
                 "target_2r": float(far), "time": r["at"]}  # fmt: skip
            if await self._paper_idea(CALM_STRATEGY, r["symbol"], s, ex):
                opened += 1
        return opened

    async def desk_paper(self, now: float | None = None) -> int:
        """Claude's own strategies (engine/analysis/ideadesk.py) at each candle's close: a paper
        trade with exactly the exits the idea was tested with. No AI needed. How many opened."""
        opened = 0
        for s in await ideadesk.due_signals(self.pool, now or time.time(), self._desk_seen):
            sp, side = s["spec"], s["side"]
            entry, stop = Decimal(str(s["entry"])), Decimal(str(s["stop"]))
            d = 1 if side == "buy" else -1
            r = abs(entry - stop)
            target = (entry + d * r * Decimal(str(sp["target_r"])) if sp["target_r"]
                      else far_target(side, entry))  # fmt: skip
            exits = {"stop0": str(stop), "atr": s["atr"], "mult": sp["trail_atr"],
                     "after_r": sp["trail_after_r"], "be_r": sp["be_r"]}  # fmt: skip
            sig = {"side": side, "entry": s["entry"], "stop": s["stop"], "time": s["time"],
                   "target_2r": float(target)}  # fmt: skip
            if await self._paper_idea(f"{ideadesk.PREFIX}{s['idea']}", s["symbol"], sig, exits):
                opened += 1
        return opened

    async def desk_review(self) -> None:
        """Ideas judged by their own paper trades; the owner hears of each verdict."""
        for x in await ideadesk.review(self.pool):
            word = {"retired": "stopped", "proven": "PROVEN on paper", "paper": "starts on paper"}
            await self.bus.publish_json(ALERTS, "jarvis.desk", {
                "severity": "important" if x["status"] == "proven" else "info",
                "agent": f"ideadesk:{x['id']}:{x['status']}", "symbol": x["symbol"],
                "title": f"Claude's idea #{x['id']} {word[x['status']]}: {x['title']}",
                "note": x["note"],
            })  # fmt: skip

    async def _paper_wide(self, sym: str, s: dict[str, Any]) -> None:
        """The same confluence idea with a four times wider stop (engine/analysis/widestop.py)."""
        w = widestop.widen(s)
        if w is not None:
            try:  # the exit scoreboard counts every idea, traded or not
                await scoreboard.add(self.pool, WIDE_STRATEGY, sym, f"{s['time']}:{s['side']}",
                                     s["side"], float(s["entry"]), w[1])  # fmt: skip
            except Exception:
                self.stats["errors"] += 1
                log.exception("scoreboard idea failed")
            await self._paper_idea(WIDE_STRATEGY, sym, w[0], w[1])

    async def _paper_idea(
        self, strategy: str, sym: str, s: dict[str, Any], exits: dict[str, Any] | None = None
    ) -> dict[str, Any] | None:
        """An idea alert as a paper trade of its idea-type strategy (paper only): entry the
        alert's close, its stop, a 2R target; the bot closes it on 1m candles with fees. One
        open per strategy and symbol (later ideas wait)."""
        row = await self.pool.fetchrow(
            "SELECT state, paused FROM strategies WHERE name = $1", strategy
        )
        if row is None or row["paused"] or row["state"] != "paper":
            return None
        lim = await LimitStore(self.pool).load(sym)
        if not s.get("stop") or not s.get("target_2r"):
            return None
        # exits the self-improvement engine earned (paper only; none while its switch is off)
        better = await evolve.for_trade(self.pool, strategy, s["side"], float(s["entry"]), exits)
        if better:
            exits, s = better, {**s, "stop": better["stop0"]}
        plan = (float(s["entry"]), float(s["stop"]), float(s["target_2r"]))
        if await entry_block(
            self.pool, lim, strategy, "paper", datetime.now(UTC), sym, s["side"], plan
        ):
            return None  # news blackout or side guard
        # sized by the bot's risk per trade (1 % of equity at most), like a bot paper trade
        cfg = await self.bot.config() if self.bot else {}
        risk = await capped_risk(self.pool, Decimal(str(cfg.get("risk_usd") or 0)))
        cv = await self.pool.fetchval("SELECT contract_value FROM products WHERE symbol = $1", sym)
        cap = (self.bot.paper_contracts if self.bot else 0) or lim.max_order_size or 100_000
        size = bot_size(risk, abs(Decimal(str(s["entry"])) - Decimal(str(s["stop"]))),
                        Decimal(cv) if cv else Decimal(1), cap) if risk > 0 else 1  # fmt: skip
        if size < 1:
            return None  # one contract risks more than the risk per trade
        risk_pts = abs(Decimal(str(s["entry"])) - Decimal(str(s["stop"])))
        return await open_paper_trade(
            self.pool, self.bus, strategy, sym, s["side"], size,
            Decimal(str(s["entry"])), Decimal(str(s["stop"])), Decimal(str(s["target_2r"])),
            f"{strategy}:{sym}:{s['time']}",
            exits or {"be_r": IDEA_BE_R, "risk_pts": float(risk_pts)},
        )  # fmt: skip

    async def run(self) -> None:
        while not self._stop:
            self.stats["cycles"] += 1
            if self.bot is not None:
                try:
                    for c in await self.bot.manage():
                        self.stats["bot_closed"] = self.stats.get("bot_closed", 0) + 1
                        log.info("bot trade closed", extra=c)
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("bot manage failed")
            if self.monitor is not None:
                try:
                    await self.monitor.check()
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("trade monitor failed")
            try:
                chosen = (await load_params(self.pool)).symbols
            except Exception:
                chosen = []
            try:
                await self.ob_signal_alerts()
            except Exception:
                self.stats["errors"] += 1
                log.exception("ob signal check failed")
            try:
                await self.conviction_paper()
            except Exception:
                self.stats["errors"] += 1
                log.exception("conviction paper check failed")
            try:  # the confirmation test: paper and alerts, never an order
                await confirm.check(self.pool, self.bus)
            except Exception:
                self.stats["errors"] += 1
                log.exception("confirmation test failed")
            try:  # the plan's stop of a running STRONG has moved: words only
                await stopalert.check(self.pool, self.bus)
            except Exception:
                self.stats["errors"] += 1
                log.exception("stop alert failed")
            try:
                await self.calm_paper()
            except Exception:
                self.stats["errors"] += 1
                log.exception("calm-month paper check failed")
            try:
                await self.desk_paper()
            except Exception:
                self.stats["errors"] += 1
                log.exception("idea desk paper check failed")
            if time.time() - self._levels >= LEVELS_EVERY_S:
                self._levels = time.time()
                try:  # key levels from past prices, for Jarvis and the chart watch
                    await keylevels.refresh(self.pool, LEVEL_SYMBOLS)
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("key levels failed")
            if time.time() - self._resolved >= RESOLVE_EVERY_S:
                self._resolved = time.time()
                try:  # score blocked signals: what the entry guards saved or missed
                    await resolve_blocks(self.pool, datetime.now(UTC))
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("entry block scoring failed")
                try:  # where each new trade was entered (trend, zone, room, stop)
                    await tag_new(self.pool)
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("entry tags failed")
                try:  # what the ideas nobody took would have made
                    await ideareplay.resolve(self.pool)
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("idea replay failed")
                try:  # the alerts learn from their results, once a day
                    await alertlearn.maybe_run(self.pool, self.bus, datetime.now(UTC))
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("alert learning failed")
                try:  # the self-improvement engine, once a day while its switch is on
                    said = await evolve.maybe_run(self.pool, self.bus, datetime.now(UTC))
                    if said:
                        log.info("self-improvement", extra={"what": said})
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("self-improvement failed")
                try:  # every idea with each exit version, for the Weekly review page
                    await scoreboard.refresh(self.pool)
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("exit scoreboard failed")
                try:  # Claude's own strategies: losers off paper, the next one on
                    await self.desk_review()
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("idea desk review failed")
            await self._maybe_tuneup(datetime.now(UTC))
            await self._maybe_papertune(datetime.now(UTC))
            if time.time() - self._edged >= EDGE_EVERY_S:
                self._edged = time.time()
                try:  # a strategy doing clearly worse than its own record: alert / pause
                    for e in await check_edges(self.pool, self.bus, datetime.now(UTC)):
                        log.warning("edge fading", extra=e)
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("edge check failed")
            for sym in [x for x in self.symbols if not chosen or x in chosen]:
                try:
                    await self.check(sym)
                except Exception:
                    self.stats["errors"] += 1
                    log.exception("setup check failed", extra={"symbol": sym})
            await self.bus.heartbeat(
                AGENT,
                {"agent": AGENT, "ts": time.time(), **self.stats},
                ttl_s=int(self.every_s * 3),
            )
            await asyncio.sleep(self.every_s)

    def stop(self) -> None:
        self._stop = True

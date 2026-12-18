"""Jarvis's trading desk: process checks a professional desk runs before and after trades.

Adapted from the ideas of tradermonty/claude-trading-skills (MIT licence, (c) 2026
TraderMonty): crypto-regime-analyzer, drawdown-circuit-breaker, pre-trade-discipline-gate and
trade-performance-coach. Re-built for one account on Delta Exchange India (BTCUSD, XAUTUSD
perpetuals) on our own data only: stored candles, Delta funding rates and the trade journal
(bot_trades, results in R). No outside APIs, no orders: every check describes, the owner and
the existing Risk -> Execution path decide.

- regime(symbol): 0-100 market health (100 = risk-on) from trend structure (daily 50/200
  averages and the 200's slope), drawdown and volatility, perpetual funding (contrarian at
  extremes) and 30-day momentum; zones RISK_ON >= 80, NEUTRAL 40-79, RISK_OFF < 40. Missing
  inputs: their weight is shared out, too few inputs -> UNKNOWN.
- circuit(strategy, symbol): TRADING_ALLOWED / COOLDOWN / HALTED from realized R: daily loss,
  a losing streak (cooldown), weekly and monthly drawdown.
- gate(...): a pre-trade checklist for one planned trade: GO / REVIEW_REQUIRED / NO_GO.
- coach(days): process review of closed trades: by setup, session, weekday, side; behaviour
  flags with evidence (revenge entries, winners given back, losses past the stop, size creep);
  next-session operating rules from the evidence.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from typing import Any

ZONES = ((80, "RISK_ON"), (40, "NEUTRAL"), (0, "RISK_OFF"))
WEIGHTS = {"trend": 0.35, "drawdown_vol": 0.25, "funding": 0.20, "momentum": 0.20}
MIN_WEIGHT = 0.55  # less than this much of the model available -> UNKNOWN

# circuit breaker (R units; the autopilot book's own daily cap is used when there is one)
DAILY_LOSS_R, STREAK_N, COOLDOWN_H, WEEKLY_R, MONTHLY_R = 3.0, 3, 12, 6.0, 10.0
REVENGE_MIN = 30  # an entry this soon after a losing close is a revenge-risk entry


def sma(xs: list[float], n: int) -> float | None:
    return sum(xs[-n:]) / n if len(xs) >= n else None


def zone(score: float) -> str:
    return next(z for lo, z in ZONES if score >= lo)


@dataclass
class Part:
    name: str
    score: float | None
    signal: str


@dataclass
class Regime:
    symbol: str
    score: float | None
    zone: str
    parts: list[Part] = field(default_factory=list)
    days: int = 0

    def text(self) -> str:
        head = (
            f"{self.symbol} regime: {self.zone}"
            + (f" ({self.score:.0f}/100)" if self.score is not None else "")
            + f", {self.days} days of prices"
        )
        rows = [
            f"- {p.name}: {p.score:.0f} - {p.signal}"
            if p.score is not None
            else f"- {p.name}: no data - {p.signal}"
            for p in self.parts
        ]
        return "\n".join([head, *rows])

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "score": round(self.score, 1) if self.score is not None else None,
            "zone": self.zone,
            "days": self.days,
            "parts": [{"name": p.name, "score": p.score, "signal": p.signal} for p in self.parts],
        }


# ------------------------------------------------------------------ regime (pure)


def trend_part(closes: list[float]) -> Part:
    if len(closes) < 220:
        return Part("trend", None, f"needs 220 daily closes, have {len(closes)}")
    px, s50, s200 = closes[-1], sma(closes, 50), sma(closes, 200)
    s200_then = sum(closes[-220:-20]) / 200
    assert s50 is not None and s200 is not None
    if px > s50 > s200:
        base, what = 90, "bull stack (price > 50d > 200d)"
    elif s50 > s200 and s200 <= px <= s50:
        base, what = 65, "pullback inside an uptrend"
    elif s50 > s200:
        base, what = 55, "below both averages, uptrend stack still intact"
    elif px > s50:
        base, what = 45, "recovery attempt (price > 50d, 50d <= 200d)"
    elif px < s50 < s200:
        base, what = 15, "bear stack (price < 50d < 200d)"
    else:
        base, what = 50, "flat"
    slope = (s200 - s200_then) / s200_then * 100
    mod = 10 if slope > 0.5 else -10 if slope < -0.5 else 0
    cross = " - 50d and 200d within 1.5%: cross watch" if abs(s50 - s200) / s200 < 0.015 else ""
    word = "rising" if mod > 0 else "falling" if mod < 0 else "flat"
    return Part("trend", max(0, min(100, base + mod)), f"{what}; 200d {word}{cross}")


def drawdown_vol_part(closes: list[float]) -> Part:
    if len(closes) < 120:
        return Part("drawdown_vol", None, f"needs 120 daily closes, have {len(closes)}")
    year = closes[-365:]
    dd = (1 - closes[-1] / max(year)) * 100
    base = next(s for lim, s in ((10, 90), (20, 75), (35, 55), (50, 35), (65, 20), (1e9, 10))
                if dd <= lim)  # fmt: skip
    rets = [math.log(b / a) for a, b in pairwise(year) if a > 0 and b > 0]

    def vol(rs: list[float]) -> float:
        m = sum(rs) / len(rs)
        return math.sqrt(sum((r - m) ** 2 for r in rs) / max(1, len(rs) - 1)) * math.sqrt(365)

    now = vol(rets[-30:])
    hist = sorted(vol(rets[i - 30 : i]) for i in range(30, len(rets) + 1, 7))
    rank = sum(1 for v in hist if v <= now) / len(hist)
    mod = 10 if rank <= 1 / 3 else -10 if rank >= 2 / 3 else 0
    score = base + mod
    if dd > 65 and mod < 0:
        score = max(score, 15)  # capitulation zone
    third = "low" if mod > 0 else "high" if mod < 0 else "middle"
    return Part("drawdown_vol", max(0, min(100, score)),
                f"{dd:.1f}% below the 1-year high; 30d volatility {now * 100:.0f}% a year,"
                f" {third} third of the year")  # fmt: skip


def funding_part(rate_8h_pct: float | None) -> Part:
    """`rate_8h_pct`: average funding in % per 8 h (Delta's `fr` is % per its interval)."""
    if rate_8h_pct is None:
        return Part("funding", None, "no funding data stored")
    r = rate_8h_pct
    for lim, s, what in ((-0.010, 80, "washed out: shorts pay longs"),
                         (0.0, 65, "skeptical: slightly negative"),
                         (0.010, 75, "neutral"),
                         (0.030, 55, "long leverage building"),
                         (0.060, 30, "crowded longs")):  # fmt: skip
        if r <= lim:
            return Part("funding", s, f"{r:+.4f}% per 8 h: {what}")
    return Part("funding", 10, f"{r:+.4f}% per 8 h: euphoric, liquidation-cascade risk")


def momentum_part(closes: list[float]) -> Part:
    if len(closes) < 31:
        return Part("momentum", None, f"needs 31 daily closes, have {len(closes)}")
    ch = (closes[-1] / closes[-31] - 1) * 100
    up = sum(1 for a, b in zip(closes[-31:-1], closes[-30:], strict=False) if b > a)
    for lim, s in ((15, 85), (5, 70), (-5, 55), (-15, 35)):
        if ch >= lim:
            return Part("momentum", s, f"{ch:+.1f}% in 30 days, {up} of 30 days up")
    return Part("momentum", 30, f"{ch:+.1f}% in 30 days ({up} up days): washout watch")


def combine(symbol: str, parts: list[Part], days: int) -> Regime:
    have = [p for p in parts if p.score is not None]
    w = sum(WEIGHTS[p.name] for p in have)
    if len(have) < 2 or w < MIN_WEIGHT:
        return Regime(symbol, None, "UNKNOWN", parts, days)
    score = sum(WEIGHTS[p.name] * float(p.score or 0) for p in have) / w
    return Regime(symbol, score, zone(score), parts, days)


# ------------------------------------------------------------------ regime (data)


async def daily_closes(pool: Any, symbol: str, days: int = 400) -> list[float]:
    """Daily closes (UTC days) from the stored series that covers the most days: the traded
    contract's 1d / 4h / 1h candles, or its mark price (is_mark), which goes back further on
    a recently listed contract (gold: ~5 weeks traded, months of mark price). One series
    at a time, never mixed."""
    since = datetime.now(UTC) - timedelta(days=days)
    best: list[float] = []
    for mark in (False, True):
        for res in ("1d", "4h", "1h"):
            rows = await pool.fetch(
                "SELECT DISTINCT ON (date_trunc('day', ts)) close FROM candles"
                " WHERE symbol = $1 AND resolution = $2 AND is_mark = $3 AND ts >= $4"
                " ORDER BY date_trunc('day', ts), ts DESC",
                symbol, res, mark, since,
            )  # fmt: skip
            if len(rows) > len(best):
                best = [float(r["close"]) for r in rows]
    return best


async def funding_8h(pool: Any, symbol: str) -> float | None:
    """Average funding over the last 24 h, as % per 8 h."""
    rows = await pool.fetch(
        "SELECT rate, interval_s FROM funding_rates WHERE symbol = $1"
        " AND ts >= now() - interval '24 hours'",
        symbol,
    )
    if not rows:
        return None
    vals = [float(r["rate"]) * 28800 / (r["interval_s"] or 28800) for r in rows]
    return sum(vals) / len(vals)


async def regime(pool: Any, symbol: str) -> Regime:
    closes = await daily_closes(pool, symbol)
    parts = [trend_part(closes), drawdown_vol_part(closes),
             funding_part(await funding_8h(pool, symbol)), momentum_part(closes)]  # fmt: skip
    return combine(symbol, parts, len(closes))


# ------------------------------------------------------------------ circuit breaker


@dataclass
class Circuit:
    state: str  # TRADING_ALLOWED | COOLDOWN | HALTED
    rules: list[dict[str, Any]]
    today_r: float
    week_r: float
    month_r: float
    streak: int
    scope: str

    def text(self) -> str:
        head = (f"Circuit breaker ({self.scope}): {self.state}. Today {self.today_r:+.2f}R,"
                f" week {self.week_r:+.2f}R, month {self.month_r:+.2f}R, losing streak"
                f" {self.streak}.")  # fmt: skip
        rows = [f"- {r['rule']}: {r['detail']} (until {r['until']:%d %b %H:%M} UTC)"
                for r in self.rules]  # fmt: skip
        return "\n".join([head, *rows]) if rows else head + " No rule active."

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state, "scope": self.scope, "today_r": round(self.today_r, 2),
            "week_r": round(self.week_r, 2), "month_r": round(self.month_r, 2),
            "streak": self.streak,
            "rules": [{**r, "until": r["until"].isoformat()} for r in self.rules],
        }  # fmt: skip


def evaluate_circuit(
    closed: list[tuple[datetime, float]], now: datetime, *, daily_r: float = DAILY_LOSS_R,
    scope: str = "all",
) -> Circuit:  # fmt: skip
    """`closed`: (closed_at, R) in time order. Pure, so the rules are easy to test."""
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week = day - timedelta(days=day.weekday())
    month = day.replace(day=1)
    today_r = sum(r for t, r in closed if t >= day)
    week_r = sum(r for t, r in closed if t >= week)
    month_r = sum(r for t, r in closed if t >= month)
    streak, last_loss = 0, None
    for t, r in reversed(closed):
        if r < 0:
            streak += 1
            last_loss = last_loss or t
        else:
            break
    rules: list[dict[str, Any]] = []
    nxt_month = (month + timedelta(days=32)).replace(day=1)
    if today_r <= -daily_r:
        rules.append({"rule": "daily_loss", "state": "HALTED", "until": day + timedelta(days=1),
                      "detail": f"{today_r:+.2f}R today (limit -{daily_r:g}R)"})  # fmt: skip
    if week_r <= -WEEKLY_R:
        rules.append({"rule": "weekly_drawdown", "state": "HALTED",
                      "until": week + timedelta(days=7),
                      "detail": f"{week_r:+.2f}R this week (limit -{WEEKLY_R:g}R)"})  # fmt: skip
    if month_r <= -MONTHLY_R:
        rules.append({"rule": "monthly_drawdown", "state": "HALTED", "until": nxt_month,
                      "detail": f"{month_r:+.2f}R this month (limit -{MONTHLY_R:g}R)"})  # fmt: skip
    if streak >= STREAK_N and last_loss and last_loss + timedelta(hours=COOLDOWN_H) > now:
        rules.append({"rule": "losing_streak", "state": "COOLDOWN",
                      "until": last_loss + timedelta(hours=COOLDOWN_H),
                      "detail": f"{streak} losses in a row: {COOLDOWN_H} h cooldown"})  # fmt: skip
    states = {r["state"] for r in rules}
    state = "HALTED" if "HALTED" in states else "COOLDOWN" if states else "TRADING_ALLOWED"
    return Circuit(state, rules, today_r, week_r, month_r, streak, scope)


async def circuit(
    pool: Any, *, strategy: str | None = "autopilot", symbol: str | None = None,
    now: datetime | None = None,
) -> Circuit:  # fmt: skip
    now = now or datetime.now(UTC)
    rows = await pool.fetch(
        "SELECT closed_at, r_mult FROM bot_trades WHERE closed_at >= $1 AND r_mult IS NOT NULL"
        " AND result IS DISTINCT FROM 'refused' AND ($2::text IS NULL OR strategy = $2)"
        " AND ($3::text IS NULL OR symbol = $3) ORDER BY closed_at",
        now - timedelta(days=40), strategy, symbol,
    )  # fmt: skip
    daily = DAILY_LOSS_R
    if strategy == "autopilot" and symbol:
        cap = await pool.fetchval(
            "SELECT daily_loss_r FROM autopilot_books WHERE symbol = $1", symbol
        )
        daily = float(cap) if cap is not None else daily
    scope = " ".join(x for x in (strategy or "all strategies", symbol or "") if x)
    return evaluate_circuit([(r["closed_at"], float(r["r_mult"])) for r in rows], now,
                            daily_r=daily, scope=scope)  # fmt: skip


# ------------------------------------------------------------------ pre-trade gate


@dataclass
class Gate:
    decision: str  # GO | REVIEW_REQUIRED | NO_GO
    checks: list[dict[str, Any]]

    def text(self) -> str:
        mark = {"pass": "ok  ", "review": "WARN", "block": "STOP"}
        rows = [f"- {mark[c['result']]} {c['check']}: {c['detail']}" for c in self.checks]
        return "\n".join([f"Pre-trade check: {self.decision}", *rows])

    def to_dict(self) -> dict[str, Any]:
        return {"decision": self.decision, "checks": self.checks}


def decide(checks: list[dict[str, Any]]) -> str:
    res = {c["result"] for c in checks}
    return "NO_GO" if "block" in res else "REVIEW_REQUIRED" if "review" in res else "GO"


async def gate(
    pool: Any, symbol: str, side: str, entry: float, stop: float | None,
    risk_usd: float | None = None, now: datetime | None = None,
) -> Gate:  # fmt: skip
    now = now or datetime.now(UTC)
    checks: list[dict[str, Any]] = []

    def add(check: str, result: str, detail: str) -> None:
        checks.append({"check": check, "result": result, "detail": detail})

    # 1. a written plan: a stop on the right side, a sane distance
    if not stop:
        add("stop", "block", "no stop-loss: a trade without a planned exit is not taken")
    elif (side == "buy" and stop >= entry) or (side == "sell" and stop <= entry):
        add("stop", "block", f"stop {stop:g} is on the wrong side of entry {entry:g}")
    else:
        pct = abs(entry - stop) / entry * 100
        if pct < 0.1:
            add("stop", "review", f"stop only {pct:.2f}% away: noise will hit it")
        elif pct > 5:
            add("stop", "review", f"stop {pct:.1f}% away: very wide for a perpetual")
        else:
            add("stop", "pass", f"stop {pct:.2f}% away")
    # 2. size within plan (the autopilot book's risk per trade as the yardstick)
    plan = await pool.fetchval("SELECT risk_usd FROM autopilot_books WHERE symbol = $1", symbol)
    if risk_usd is None:
        add("size", "review", "risk in $ not given: size it from the stop first")
    elif plan is not None and risk_usd > float(plan) * 2:
        add("size", "review", f"${risk_usd:g} at risk, over twice the book's ${float(plan):g}")
    else:
        add("size", "pass", f"${risk_usd:g} at risk")
    # 3. revenge risk: a losing close (journal) in the last REVENGE_MIN minutes
    last = await pool.fetchval(
        "SELECT max(closed_at) FROM bot_trades WHERE r_mult < 0 AND closed_at >= $1"
        " AND closed_at <= $2",
        now - timedelta(minutes=REVENGE_MIN), now,
    )  # fmt: skip
    if last is not None:
        mins = int((now - last).total_seconds() // 60)
        add("revenge", "block", f"a losing trade closed {mins} min ago: wait"
            f" {REVENGE_MIN - mins} more minutes")  # fmt: skip
    else:
        add("revenge", "pass", f"no losing close in the last {REVENGE_MIN} min")
    # 4. circuit breaker (all strategies on this symbol)
    cb = await circuit(pool, strategy=None, symbol=symbol, now=now)
    res = {"HALTED": "block", "COOLDOWN": "review"}.get(cb.state, "pass")
    add("circuit", res, cb.text().split("\n")[0])
    # 5. regime: trading against the market's posture
    rg = await regime(pool, symbol)
    if rg.zone == "UNKNOWN":
        add("regime", "pass", "not enough history for a regime read")
    elif (side == "buy" and rg.zone == "RISK_OFF") or (side == "sell" and rg.zone == "RISK_ON"):
        add("regime", "review", f"a {side} against a {rg.zone} market ({rg.score:.0f}/100)")
    else:
        add("regime", "pass", f"{rg.zone} ({rg.score:.0f}/100)")
    return Gate(decide(checks), checks)


# ------------------------------------------------------------------ coach


async def coach(pool: Any, days: int = 30, symbol: str | None = None) -> str:
    since = datetime.now(UTC) - timedelta(days=days)
    rows = await pool.fetch(
        "SELECT symbol, side, strategy, mode, opened_at, closed_at, r_mult, mfe_r, mae_r,"
        " risk_usd, context->>'setup' AS setup, context->>'session' AS session"
        " FROM bot_trades WHERE closed_at >= $1 AND r_mult IS NOT NULL"
        " AND result IS DISTINCT FROM 'refused' AND ($2::text IS NULL OR symbol = $2)"
        " ORDER BY closed_at",
        since, symbol,
    )  # fmt: skip
    if not rows:
        return f"No closed trades in the last {days} days to review."
    rs = [float(r["r_mult"]) for r in rows]
    n, wins = len(rs), sum(1 for r in rs if r > 0)
    out = [f"Process review, last {days} days: {n} trades, win rate {wins / n:.0%},"
           f" expectancy {sum(rs) / n:+.2f}R a trade, total {sum(rs):+.1f}R."]  # fmt: skip

    def buckets(key: str) -> list[tuple[str, int, float]]:
        g: dict[str, list[float]] = {}
        for r in rows:
            g.setdefault(str(r[key] or "-"), []).append(float(r["r_mult"]))
        return sorted(((k, len(v), sum(v) / len(v)) for k, v in g.items()), key=lambda x: -x[2])

    weekday = [(r["opened_at"].strftime("%a"), float(r["r_mult"])) for r in rows]
    wd: dict[str, list[float]] = {}
    for d, r in weekday:
        wd.setdefault(d, []).append(r)
    for name, b in (("By setup", buckets("setup")), ("By session", buckets("session")),
                    ("By side", buckets("side")),
                    ("By weekday", sorted(((k, len(v), sum(v) / len(v)) for k, v in wd.items()),
                                          key=lambda x: -x[2]))):  # fmt: skip
        out.append(f"{name}: " + "; ".join(f"{k} {c} trades {a:+.2f}R" for k, c, a in b))
    # behaviour flags, with evidence
    flags = []
    revenge = []
    for i, r in enumerate(rows):
        prev = [p for p in rows[:i] if p["symbol"] == r["symbol"] and float(p["r_mult"]) < 0
                and timedelta(0) <= r["opened_at"] - p["closed_at"]
                <= timedelta(minutes=REVENGE_MIN)]  # fmt: skip
        if prev:
            revenge.append(float(r["r_mult"]))
    if revenge:
        flags.append(f"revenge-risk entries (within {REVENGE_MIN} min of a loss): {len(revenge)},"
                     f" averaging {sum(revenge) / len(revenge):+.2f}R")  # fmt: skip
    gave = [r for r in rows if (r["mfe_r"] or 0) >= 1.5 and float(r["r_mult"]) <= 0.2]
    if gave:
        flags.append(f"winners given back (were +1.5R or more, closed at +0.2R or less):"
                     f" {len(gave)}")  # fmt: skip
    past = [r for r in rows if float(r["r_mult"]) < -1.2]
    if past:
        flags.append(f"losses past the stop (worse than -1.2R): {len(past)}, worst"
                     f" {min(float(r['r_mult']) for r in past):+.2f}R")  # fmt: skip
    creep = 0
    for a, b in pairwise(rows):
        if float(a["r_mult"]) < 0 and float(b["risk_usd"]) > float(a["risk_usd"]) * 1.2:
            creep += 1
    if creep:
        flags.append(f"size creep after a loss (risk up 20%+ on the next trade): {creep} times")
    out.append("Behaviour flags: " + ("; ".join(flags) if flags else "none found in the data."))
    # next-session operating rules, from the evidence only
    rules = []
    for k, c, a in buckets("setup") + buckets("session"):
        if c >= 5 and a <= -0.2:
            rules.append(f"skip or shrink '{k}' ({c} trades, {a:+.2f}R each)")
    best = [b for b in buckets("setup") if b[1] >= 5 and b[2] >= 0.2]
    if best:
        rules.append(f"favour '{best[0][0]}' ({best[0][1]} trades, {best[0][2]:+.2f}R each)")
    if revenge:
        rules.append(f"no new entry within {REVENGE_MIN} min of a loss")
    if gave:
        rules.append("review break-even / trailing once a trade reaches +1.5R")
    out.append("Next-session operating rules: " + ("; ".join(rules) if rules else
               "not enough evidence yet (5+ trades per bucket); keep collecting."))  # fmt: skip
    out.append("Process review only: it judges how trades were run, not what to buy or sell.")
    return "\n".join(out)

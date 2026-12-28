"""The exit scoreboard: every idea of the self-improvement engine's paper bots, replayed with each
exit version side by side, so the owner sees from the first week which one is ahead.

Every idea counts, also the ones no trade was opened on (one was running already), so there are
many times more of them than trades. It only measures: evolve.py never reads it, because switching
exits on this evidence did worse on old prices (docs/strategies/self_improvement.md, "Can it be
faster?"). Ideas still running count at the price now, or quick losses would show before slow
winners. A version is only called clearly ahead or behind over weeks, not ideas: ideas of one week
ride the same move.
"""

from __future__ import annotations

import asyncio
import json
import math
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import evolve
from engine.analysis import evolve_rules as R
from engine.analysis.widestop import WIDER
from engine.strategies.registry import WIDE_STRATEGY, strategy_name

DAYS = 180
SETTLE = timedelta(minutes=10)  # the newest candles can arrive late
PER_PASS = 20  # ideas replayed in one go: the alerts must not wait
MIN_IDEAS, MIN_WEEKS = 20, 2  # before that: too early to say anything
CLEAR_WEEKS, CLEAR_T = 8, 3.5  # strict: a dozen versions are compared, one always looks good


def versions(in_use: R.Exits | None = None) -> dict[str, R.Exits]:
    """Name -> exits: the bot's own, every version with one setting changed, and what is in use."""
    out = {evolve.key(R.BASE): dict(R.BASE)}
    for k, vals in R.STEPS.items():
        for v in vals:
            x = {**R.BASE, k: v}
            out[evolve.key(x)] = x
    if in_use:
        out[evolve.key(in_use)] = in_use
    return out


def label(x: R.Exits) -> str:
    said = [evolve.words(k + ("+" if x[k] > R.BASE[k] else "-"), x) for k in R.STEPS
            if x[k] != R.BASE[k]]  # fmt: skip
    return " and ".join(said) or "its own exits"


async def _in_use(pool: Any, strategy: str) -> R.Exits:
    return await evolve.exits_of(pool, strategy) if await evolve.enabled(pool) else dict(R.BASE)


async def add(pool: Any, strategy: str, symbol: str, key: str, side: str, entry: float,
              exits: dict[str, Any], calm: bool | None = None) -> bool:  # fmt: skip
    """One idea with the bot's own exits; the same candle's idea again is not counted twice.
    True when it is a new one."""
    return bool(await pool.fetchval(
        "INSERT INTO exit_ideas (strategy, symbol, key, side, entry, exits, calm)"
        " VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7) ON CONFLICT DO NOTHING RETURNING id",
        strategy, symbol, key, side, entry, json.dumps(exits), calm,
    ))  # fmt: skip


async def refresh(pool: Any, now: datetime | None = None, limit: int = PER_PASS) -> int:
    """Move the ideas not read since the last closed 4h candle on. How many were."""
    now = now or datetime.now(UTC)
    cut = (now - SETTLE).replace(second=0, microsecond=0)
    bar = datetime.fromtimestamp(cut.timestamp() // evolve.FOUR_H * evolve.FOUR_H, UTC)
    rows = []
    for s in evolve.BOTS:
        use = await _in_use(pool, s)
        rows += [(r, use) for r in await pool.fetch(
            "SELECT * FROM exit_ideas WHERE strategy = $1 AND at > $2::timestamptz AND at < $3"
            " AND ((NOT done AND coalesce(upto, at) < $3)"
            "  OR (done AND runs <> '{}' AND NOT runs ? $4))"
            " ORDER BY upto NULLS FIRST, at LIMIT $5",
            s, now - timedelta(days=DAYS), bar, evolve.key(use), limit,
        )]  # fmt: skip
    if not rows:
        return 0
    paths = await evolve._paths_for(pool, [r for r, _ in rows], now)
    for r, use in rows:
        await _advance(pool, r, versions(use), paths, cut)
    return len(rows)


async def _advance(pool: Any, r: Any, xs: dict[str, R.Exits], paths: dict[str, Any],
                   cut: datetime) -> None:  # fmt: skip
    first = r["at"].replace(second=0, microsecond=0) + timedelta(minutes=1)
    end = first + timedelta(days=evolve.HOLD_DAYS)
    own, had = evolve._load(r["exits"]), evolve._load(r["runs"])
    going = r["upto"] is not None and all(k in had for k in xs)  # else from the start
    against = evolve.turned(paths[r["symbol"]], r["side"], first.timestamp())
    runs = {}
    for k, x in xs.items():
        run = evolve.Replay(r["side"], r["entry"], evolve.dress(r["side"], r["entry"], own, x),
                            against)  # fmt: skip
        if going:
            run.stop, run.best, run.last, run.exit = had[k][:4]
        runs[k] = run
    at, stop, seen = max(first, r["upto"]) if going else first, min(cut, end), going
    while at < stop and any(x.exit is None for x in runs.values()):
        rows = await pool.fetch(
            "SELECT extract(epoch FROM ts)::float8 AS t, high::float8 AS h, low::float8 AS l,"
            " close::float8 AS c FROM candles WHERE symbol = $1 AND resolution = '1m'"
            " AND NOT is_mark AND ts >= $2 AND ts < $3 ORDER BY ts",
            r["symbol"], at, min(at + evolve.CHUNK, stop),
        )  # fmt: skip
        seen = seen or bool(rows)
        await asyncio.to_thread(evolve._feed, list(runs.values()),
                                [(b["t"], b["h"], b["l"], b["c"]) for b in rows])  # fmt: skip
        at += evolve.CHUNK
    taker = float(await pool.fetchval(
        "SELECT raw->>'taker_commission_rate' FROM products WHERE symbol = $1", r["symbol"]
    ) or 0.0005)  # fmt: skip
    save = {k: [x.stop, x.best, x.last, x.exit, round(x.r(taker), 4)] for k, x in runs.items()}
    done = cut >= end or all(x.exit is not None for x in runs.values())
    await pool.execute(
        "UPDATE exit_ideas SET runs = $2::jsonb, upto = $3, done = $4 WHERE id = $1",
        r["id"], json.dumps(save if seen else {}), cut, done,
    )  # fmt: skip


# ---------------------------------------------------------------- the board


def weekly_t(diffs: list[float], weeks: list[int]) -> float:
    """t of the average difference with each week as one piece of evidence."""
    n = len(diffs)
    if not n:
        return 0.0
    m = sum(diffs) / n
    by: dict[int, float] = {}
    for d, w in zip(diffs, weeks, strict=True):
        by[w] = by.get(w, 0.0) + d - m
    g = len(by)
    if g < 2:
        return 0.0
    v = sum(s * s for s in by.values()) * g / (g - 1)
    return m * n / math.sqrt(v) if v > 1e-12 else 0.0


def verdict(diffs: list[float], weeks: list[int]) -> str:
    """early / luck / ahead / behind, against the bot's own exits."""
    g = len(set(weeks))
    if len(diffs) < MIN_IDEAS or g < MIN_WEEKS:
        return "early"
    t = weekly_t(diffs, weeks)
    if g < CLEAR_WEEKS or abs(t) < CLEAR_T:
        return "luck"
    return "ahead" if t > 0 else "behind"


async def board(pool: Any) -> dict[str, Any]:
    """Per bot every version, best first: R and dollars an idea after fees, at the
    shown size (the same dollars at risk for every version), and how sure the difference is."""
    rows = await pool.fetch(
        "SELECT x.strategy, x.symbol, x.entry, x.exits, x.at, x.runs, x.done,"
        " coalesce(p.contract_value, 0)::float8 AS cv,"  # an unknown size: no dollars
        " shown_lots(x.symbol, coalesce(p.contract_value, 1)) AS lots FROM exit_ideas x"
        " LEFT JOIN products p ON p.symbol = x.symbol"
        " WHERE x.at > now() - make_interval(days => $1) ORDER BY x.at",
        DAYS,
    )
    base = evolve.key(R.BASE)
    bots = []
    for s in evolve.BOTS:
        use = await _in_use(pool, s)
        got = []
        for r in rows:
            runs = evolve._load(r["runs"])
            if r["strategy"] != s or base not in runs:
                continue
            # what 1R is worth: the wide stop is traded with a quarter of the size
            usd = abs(r["entry"] - float(evolve._load(r["exits"])["stop0"])) * r["cv"] * r["lots"]
            usd /= WIDER if s == WIDE_STRATEGY else 1
            got.append((int(r["at"].timestamp() // 604_800), runs, usd, r["done"], r["symbol"]))
        out = []
        for k, x in versions(use).items():
            z = [(w, runs[k][4], runs[base][4], usd) for w, runs, usd, _, _ in got if k in runs]
            if not z:
                continue
            diffs = [a - b for _, a, b, _ in z]
            out.append({
                "key": k, "what": label(x), "own": k == base, "in_use": k == evolve.key(use),
                "avg_r": round(sum(a for _, a, _, _ in z) / len(z), 3),
                "won": sum(a > 0 for _, a, _, _ in z), "ideas": len(z),
                "usd": round(sum(a * u for _, a, _, u in z) / len(z), 2),
                "gain_r": round(sum(diffs) / len(diffs), 3),
                "gain_usd": round(sum((a - b) * u for _, a, b, u in z) / len(z), 2),
                "verdict": "own" if k == base else verdict(diffs, [w for w, *_ in z]),
            })  # fmt: skip
        out.sort(key=lambda v: (-v["avg_r"], not v["own"]))
        count: dict[str, int] = {}
        for g in got:
            count[g[4]] = count.get(g[4], 0) + 1
        bots.append({
            "strategy": s, "name": strategy_name(s), "ideas": len(got),
            "running": sum(not g[3] for g in got), "weeks": len({g[0] for g in got}),
            "symbols": count, "versions": out,
        })  # fmt: skip
    return {"days": DAYS, "waiting": sum(evolve._load(r["runs"]) == {} for r in rows),
            "bots": bots}  # fmt: skip


SAID = {"early": "too early", "luck": "could be luck", "ahead": "clearly ahead so far",
        "behind": "clearly behind so far", "own": "the bot's own"}  # fmt: skip


def text(b: dict[str, Any]) -> str:
    """For Jarvis."""
    lines = [
        f"Exit scoreboard, last {b['days']} days: every idea of the paper bots replayed with each"
        " exit version, after fees, running ones at the price now. Measured only: it changes"
        " nothing, and a leader here often changes."
    ]
    for x in b["bots"]:
        if not x["ideas"]:
            lines.append(f"- {x['name']}: no ideas replayed yet")
            continue
        lines.append(f"- {x['name']}: {x['ideas']} ideas ({x['running']} still running) over"
                     f" {x['weeks']} weeks")  # fmt: skip
        top = [v for v in x["versions"][:4] if not v["own"]][:3]
        for v in [*(v for v in x["versions"] if v["own"]), *top]:
            line = f"  - {v['what']}: {v['avg_r']:+.2f}R ({v['usd']:+,.0f} dollars) an idea"
            if not v["own"]:
                line += f", {v['gain_r']:+.2f}R against its own ({SAID[v['verdict']]})"
            lines.append(line + ("; in use" if v["in_use"] and not v["own"] else ""))
    return "\n".join(lines)


def strong_key(now: datetime) -> str:
    """STRONG ideas: at most one per symbol and 4h candle, as in the study."""
    return str(int(now.timestamp() // evolve.FOUR_H))

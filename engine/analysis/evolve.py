"""The self-improvement engine: the paper bots with fixed exits improve them, one change at a time.

Behind a switch the owner holds (Weekly review page; off by default), PAPER ONLY. A daily loop,
no AI:

1. find: the last PAST finished paper trades are replayed with every exit one step away; what would
   have helped most, and what earlier trials taught, picks the change to try
2. test: each NEW paper trade is replayed with the new exits beside the present ones (same entry,
   same prices), so luck in the market hits both; the past only picks, new trades decide
3. keep or drop by the fixed rules in evolve_rules.py, which nothing here can change
4. watch: a kept change that does worse than the old one on its next trades goes back by itself
5. remember: which kinds of change helped moves them up or down in the queue

Checked on old prices (docs/strategies/self_improvement.md): under pure luck it costs nothing, a
real improvement is found, but on the real history nothing it found lasted. It can never change a
live setting, a size, a risk limit, an open trade or its own rules. Switching it off gives every new
trade the bot's own exits again.
"""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import evolve_rules as R
from engine.analysis.verdict import after_fees
from engine.strategies.data import load_resampled
from engine.strategies.registry import CONVICTION_STRATEGY, WIDE_STRATEGY, strategy_name
from engine.strategies.ta import Bar, ema

# the paper bots whose exits nothing else tunes; the others have the nightly paper tuner
BOTS = (WIDE_STRATEGY, CONVICTION_STRATEGY)
PAST = 40  # finished trades replayed to pick a change
BAN_DAYS = 120  # a change that failed is not tried again for this long
HOLD_DAYS = 60  # a replay still open after this ends at the price then
CHUNK = timedelta(days=3)
WARM = timedelta(days=40)  # candles before a trade for the 4h trend
FOUR_H = 14_400
ACTIVE = ("testing", "watching")


def _load(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str | bytes) else v


def key(x: R.Exits) -> str:
    return " ".join(f"{k}{x[k]:g}" for k in R.STEPS)


def words(kind: str, x: R.Exits) -> str:
    """One change in plain words."""
    k = kind[:-1]
    v = x[k]
    if k == "flip":
        return "leave when the 4h trend turns" if v else "stay in when the 4h trend turns"
    if k == "be":
        return f"stop to the entry at +{v:g}R" if v else "no stop to the entry"
    if k == "start":
        return f"start trailing at +{v:g}R"
    if k == "trail":
        return f"trailing stop {'further' if kind[-1] == '+' else 'closer'} behind ({v:g}x)"
    return f"first stop {'wider' if kind[-1] == '+' else 'tighter'} ({v:g}x)"


def dress(side: str, entry: float, exits: dict[str, Any], x: R.Exits) -> dict[str, Any]:
    """The bot's own `exits` (bot.paper_exit_trail) with the version `x`; the own ones kept as
    `base`, so later versions start from them again."""
    base = exits.get("base") or {k: exits[k] for k in ("stop0", "atr", "mult")}
    d = 1 if side == "buy" else -1
    stop = entry - d * abs(entry - float(base["stop0"])) * x["stop"]
    return {"stop0": f"{stop:.8g}", "atr": base["atr"], "mult": float(base["mult"]) * x["trail"],
            "after_r": x["start"], "be_r": x["be"], "flip": x["flip"], "base": base}  # fmt: skip


class Replay:
    """One trade with one set of exits, fed 1m candles (time, high, low, close). As the paper bot
    does it: a candle meets the stop before it can move it."""

    def __init__(self, side: str, entry: float, exits: dict[str, Any], against: float | None):
        self.d = 1 if side == "buy" else -1
        self.side, self.entry = side, entry
        self.first = self.stop = float(exits["stop0"])
        self.risk = abs(entry - self.stop)
        self.dist = float(exits["atr"]) * float(exits["mult"])
        self.after, self.be = float(exits["after_r"]), float(exits["be_r"])
        self.against = against if exits.get("flip") else None
        self.best = self.last = entry
        self.exit: float | None = None

    def feed(self, bars: list[tuple[float, float, float, float]]) -> None:
        d = self.d
        for t, hi, lo, close in bars:
            if self.exit is not None:
                return
            if self.against is not None and t >= self.against:
                self.exit = self.last
                return
            if ((lo if d > 0 else hi) - self.stop) * d <= 0:
                self.exit = self.stop
                return
            self.last = close
            self.best = max(self.best, hi) if d > 0 else min(self.best, lo)
            gain = (self.best - self.entry) * d
            if self.be and gain >= self.be * self.risk and (self.entry - self.stop) * d > 0:
                self.stop = self.entry
            if gain >= self.after * self.risk:
                t_ = self.best - d * self.dist
                if (t_ - self.stop) * d > 0:
                    self.stop = t_

    def r(self, taker: float) -> float:
        px = self.exit if self.exit is not None else self.last
        return after_fees(self.side, self.entry, self.first, px, taker, taker)


# ---------------------------------------------------------------- the 4h trend, for "flip"


def trend_4h(bars: list[Bar]) -> list[tuple[int, int]]:
    """(close time, +1 / -1 / 0) per 4h bar: the close beyond EMA 20 beyond EMA 50."""
    closes = [b.close for b in bars]
    fast, slow = ema(closes, 20), ema(closes, 50)
    return [
        (b.time + FOUR_H, 1 if c > f > s else -1 if c < f < s else 0) if i >= 55 else
        (b.time + FOUR_H, 0)
        for i, (b, c, f, s) in enumerate(zip(bars, closes, fast, slow, strict=True))
    ]  # fmt: skip


async def trends(pool: Any, symbol: str, since: datetime, now: datetime) -> list[tuple[int, int]]:
    _, bars = await load_resampled(pool, symbol, since - WARM, now, [240])
    done = now.timestamp()
    return trend_4h([b for b in bars[240] if b.time + FOUR_H <= done])


def turned(path: list[tuple[int, int]], side: str, since: float) -> int | None:
    """When the 4h trend first stood against a trade opened at `since`."""
    d = 1 if side == "buy" else -1
    return next((t for t, x in path if t > since and x == -d), None)


_paths: dict[str, tuple[float, float, list[tuple[int, int]]]] = {}


async def turned_now(pool: Any, symbol: str, side: str, since: datetime) -> int | None:
    """`turned` for an open paper trade; the trend is read again once per closed 4h candle."""
    now = datetime.now(UTC)
    bar = now.timestamp() // FOUR_H
    got = _paths.get(symbol)
    first = since.timestamp()
    # the candle's last minute can arrive late: read again in its first ten minutes
    late = got is not None and now.timestamp() % FOUR_H < 600 and time.time() - got[0] > 60
    if got is None or got[0] // FOUR_H != bar or got[1] > first or late:
        got = (time.time(), first, await trends(pool, symbol, since, now))
        _paths[symbol] = got
    return turned(got[2], side, first)


# ---------------------------------------------------------------- the switch and the bots' exits


async def enabled(pool: Any) -> bool:
    return bool(await pool.fetchval("SELECT enabled FROM evolve_switch WHERE id = 1"))


async def exits_of(pool: Any, strategy: str) -> R.Exits:
    """What the bot has earned; its own exits when there is nothing or it is outside the fence."""
    x = _load(await pool.fetchval("SELECT exits FROM evolve_bots WHERE strategy = $1", strategy))
    return x if x and R.valid(x) else dict(R.BASE)


async def _set(con: Any, strategy: str, x: R.Exits) -> None:
    if not R.valid(x):
        raise ValueError(f"exits outside the fence: {x}")
    await con.execute(
        "INSERT INTO evolve_bots (strategy, exits) VALUES ($1, $2::jsonb) ON CONFLICT (strategy)"
        " DO UPDATE SET exits = $2::jsonb, updated_at = now()",
        strategy, json.dumps(x),
    )  # fmt: skip


async def for_trade(pool: Any, strategy: str, side: str, entry: float,
                    exits: dict[str, Any] | None) -> dict[str, Any] | None:  # fmt: skip
    """The exits a new paper trade opens with: the earned ones while the switch is on, else None
    (= the bot's own)."""
    if strategy not in BOTS or not exits or not await enabled(pool):
        return None
    x = await exits_of(pool, strategy)
    out = dress(side, entry, exits, x)
    return out if x != R.BASE and float(out["stop0"]) > 0 else None


async def switch(pool: Any, on: bool, actor: str) -> bool:
    """On or off; False when it was that already. Off: running trials stop, and a change still
    being watched goes back."""
    async with pool.acquire() as con, con.transaction():
        done = await con.fetchval(
            "UPDATE evolve_switch SET enabled = $1, changed_at = now(), changed_by = $2,"
            " ran_day = NULL, note = '' WHERE id = 1 AND enabled <> $1 RETURNING 1",
            on, actor,
        )  # fmt: skip
        if done is None:
            return False
        if not on:
            for t in await con.fetch("SELECT * FROM evolve_trials WHERE status = 'watching'"):
                await _set(con, t["strategy"], _load(t["before"]))
            await con.execute(
                "UPDATE evolve_trials SET status = 'stopped', decided_at = now(),"
                " note = 'switched off before it was decided' WHERE status = ANY($1::text[])",
                list(ACTIVE),
            )
    return True


async def propose_on(pool: Any, bus: Any, why: str) -> int | None:
    """Jarvis's card: only the owner's approval switches it on."""
    from engine.analysis.tuneup import _propose

    return await _propose(pool, bus, "self_improve", "paper", {"enabled": True},
                          "Switch self-improvement on (paper bots only)", why, why)  # fmt: skip


async def undo(pool: Any, tid: int) -> tuple[bool, str]:
    """The owner takes one kept change back, if nothing was changed on that bot since."""
    async with pool.acquire() as con, con.transaction():
        t = await con.fetchrow("SELECT * FROM evolve_trials WHERE id = $1 FOR UPDATE", tid)
        if t is None:
            return False, f"No change #{tid}."
        what = f"{strategy_name(t['strategy'])}: {words(t['kind'], _load(t['after']))}"
        cur = _load(await con.fetchval("SELECT exits FROM evolve_bots WHERE strategy = $1",
                                       t["strategy"]))  # fmt: skip
        if t["status"] not in ("watching", "good") or cur != _load(t["after"]):
            return False, f"{what} is not in use, or was changed again since."
        await _set(con, t["strategy"], _load(t["before"]))
        await con.execute(
            "UPDATE evolve_trials SET status = 'undone', decided_at = now() WHERE id = $1", tid
        )
        # a test that ran on top of it compared with exits no longer in use
        await con.execute(
            "UPDATE evolve_trials SET status = 'stopped', decided_at = now(), note = 'the change"
            " under it was undone' WHERE strategy = $1 AND status = 'testing'",
            t["strategy"],
        )
    return True, f"Undone: {what} (paper only)."


# ---------------------------------------------------------------- the daily step


async def _trades(pool: Any, strategy: str, *, since: datetime | None = None) -> list[Any]:
    """Paper trades with replayable exits, oldest first: all opened after `since`, or the last
    PAST finished ones."""
    q = ("SELECT id, symbol, side, entry::float8 AS entry, coalesce(filled_at, opened_at) AS at,"
         " trail FROM bot_trades WHERE mode = 'paper' AND strategy = $1 AND trail ? 'stop0'"
         " AND trail ? 'atr' AND filled_at IS NOT NULL")  # fmt: skip
    if since is not None:
        return list(await pool.fetch(q + " AND opened_at > $2 ORDER BY opened_at", strategy, since))
    rows = await pool.fetch(
        q + " AND closed_at IS NOT NULL ORDER BY opened_at DESC LIMIT $2", strategy, PAST
    )
    return list(reversed(rows))


def _feed(runs: list[Replay], bars: list[tuple[float, float, float, float]]) -> None:
    for r in runs:
        r.feed(bars)


async def replay(pool: Any, t: Any, xs: list[R.Exits], paths: dict[str, Any],
                 now: datetime) -> list[float | None]:  # fmt: skip
    """R of trade `t` with each of `xs`; None while one is still open. Finished ones are saved."""
    have = {r["exits"]: float(r["r"]) for r in await pool.fetch(
        "SELECT exits, r FROM evolve_replays WHERE trade_id = $1", t["id"])}  # fmt: skip
    todo = [x for x in xs if key(x) not in have]
    if todo:
        own = _load(t["trail"])
        start = t["at"].replace(second=0, microsecond=0) + timedelta(minutes=1)
        end = start + timedelta(days=HOLD_DAYS)
        against = None
        if any(x["flip"] for x in todo):
            against = turned(paths[t["symbol"]], t["side"], start.timestamp())
        runs = [Replay(t["side"], t["entry"], dress(t["side"], t["entry"], own, x), against)
                for x in todo]  # fmt: skip
        taker = float(
            await pool.fetchval(
                "SELECT raw->>'taker_commission_rate' FROM products WHERE symbol = $1", t["symbol"]
            )
            or 0.0005
        )
        at = start
        while at < min(end, now) and any(r.exit is None for r in runs):
            rows = await pool.fetch(
                "SELECT extract(epoch FROM ts)::float8 AS t, high::float8 AS h, low::float8 AS l,"
                " close::float8 AS c FROM candles WHERE symbol = $1 AND resolution = '1m'"
                " AND NOT is_mark AND ts >= $2 AND ts < $3 ORDER BY ts",
                t["symbol"], at, min(at + CHUNK, end, now),
            )  # fmt: skip
            bars = [(r["t"], r["h"], r["l"], r["c"]) for r in rows]
            await asyncio.to_thread(_feed, runs, bars)
            at += CHUNK
        for x, run in zip(todo, runs, strict=True):
            if run.exit is None and now < end:
                continue
            have[key(x)] = run.r(taker)
            await pool.execute(
                "INSERT INTO evolve_replays (trade_id, exits, r) VALUES ($1, $2, $3)"
                " ON CONFLICT DO NOTHING",
                t["id"], key(x), have[key(x)],
            )  # fmt: skip
    return [have.get(key(x)) for x in xs]


async def diffs(pool: Any, trades: list[Any], old: R.Exits, new: R.Exits, paths: dict[str, Any],
                now: datetime) -> list[float]:  # fmt: skip
    """New minus old per trade, in order, up to the first one still open in either: skipping it
    would count quick losses before slow winners."""
    out = []
    for t in trades:
        a, b = await replay(pool, t, [old, new], paths, now)
        if a is None or b is None:
            break
        out.append(b - a)
    return out


async def _paths_for(pool: Any, trades: list[Any], now: datetime) -> dict[str, Any]:
    first: dict[str, datetime] = {}
    for t in trades:
        first[t["symbol"]] = min(first.get(t["symbol"], t["at"]), t["at"])
    return {s: await trends(pool, s, at, now) for s, at in first.items()}


async def record(pool: Any) -> dict[str, tuple[int, int]]:
    """{kind of change: (kept, tried)} over every bot: what the engine learned about itself."""
    return {r["kind"]: (r["kept"], r["tried"]) for r in await pool.fetch(
        "SELECT kind, count(*) FILTER (WHERE status IN ('watching', 'good'))::int AS kept,"
        " count(*)::int AS tried FROM evolve_trials WHERE status NOT IN ('testing', 'stopped')"
        " GROUP BY kind")}  # fmt: skip


async def _decide(pool: Any, t: Any, status: str, note: str, s: dict[str, Any],
                  use: R.Exits | None, now: datetime) -> None:  # fmt: skip
    async with pool.acquire() as con, con.transaction():
        # nothing when it was undone or switched off meanwhile
        ok = await con.fetchval(
            "UPDATE evolve_trials SET status = $2, note = $3, result = $4::jsonb,"
            " kept_at = CASE WHEN $2 = 'watching' THEN $5::timestamptz ELSE kept_at END,"
            " decided_at = CASE WHEN $2 = 'watching' THEN NULL ELSE $5::timestamptz END"
            " WHERE id = $1 AND status = $6 RETURNING 1",
            t["id"], status, note, json.dumps(s), now, t["status"],
        )  # fmt: skip
        if ok and use is not None:
            await _set(con, t["strategy"], use)


async def step(pool: Any, bus: Any, strategy: str, now: datetime) -> str:
    """One bot's turn: judge what is running, else start the next trial. What happened."""
    name = strategy_name(strategy)
    row = await pool.fetchrow("SELECT state, paused FROM strategies WHERE name = $1", strategy)
    if row is None or row["paused"] or row["state"] != "paper":
        return f"{name}: not trading on paper"
    t = await pool.fetchrow(
        "SELECT * FROM evolve_trials WHERE strategy = $1 AND status = ANY($2::text[])",
        strategy, list(ACTIVE),
    )  # fmt: skip
    if t is not None:
        old, new = _load(t["before"]), _load(t["after"])
        what = words(t["kind"], new)
        testing = t["status"] == "testing"
        new_trades = await _trades(pool, strategy, since=t["started_at"] if testing
                                   else t["kept_at"])  # fmt: skip
        paths = await _paths_for(pool, new_trades, now)
        ds = await diffs(pool, new_trades, old, new, paths, now)
        s = R.summary(ds[: R.LAST if testing else R.WATCH])
        said = f"{s['gain']:+.2f}R a trade over {s['n']} new trades"
        out = R.judge(ds) if testing else R.judge_watch(ds)
        if out in ("testing", "watching"):
            await pool.execute("UPDATE evolve_trials SET result = $2::jsonb WHERE id = $1",
                               t["id"], json.dumps(s))  # fmt: skip
            return f"{name}: {out} '{what}' ({said})"
        if out == "keep":
            await _decide(pool, t, "watching", f"{said}; in use, still watched", s, new, now)
            await _tell(
                bus, t, f"Paper improvement kept · {name}",
                f"New exits: {what}. Against the old ones: {said}, after fees. If it does worse"
                " from here it goes back.",
            )  # fmt: skip
        elif out == "drop":
            await _decide(pool, t, "dropped", f"not clearly better: {said}", s, None, now)
        elif out == "good":
            await _decide(pool, t, "good", f"held up: {said}", s, None, now)
        else:
            await _decide(pool, t, "back", f"did worse once in use: {said}", s, old, now)
            await _tell(bus, t, f"Paper improvement taken back · {name}",
                        f"{what}. Against the old exits: {said}.")  # fmt: skip
        return f"{name}: '{what}' { ({'keep': 'kept', 'drop': 'dropped'}.get(out, out)) } ({said})"
    return await _start(pool, strategy, name, now)


async def _start(pool: Any, strategy: str, name: str, now: datetime) -> str:
    cur = await exits_of(pool, strategy)
    banned = {key(_load(r["after"])) for r in await pool.fetch(
        "SELECT after FROM evolve_trials WHERE strategy = $1 AND status IN ('dropped', 'back',"
        " 'undone') AND decided_at > $2::timestamptz - make_interval(days => $3)",
        strategy, now, BAN_DAYS)}  # fmt: skip
    options = [(k, x) for k, x in R.moves(cur) if key(x) not in banned]
    past = await _trades(pool, strategy)
    paths = await _paths_for(pool, past, now)
    rs = [await replay(pool, t, [cur, *(x for _, x in options)], paths, now) for t in past]
    scored = [
        (
            k,
            x,
            [b - a for a, b in ((r[0], r[i + 1]) for r in rs) if a is not None and b is not None],
        )
        for i, (k, x) in enumerate(options)
    ]
    best = R.pick(scored, await record(pool))
    if best is None:
        return f"{name}: nothing looks better than the present exits"
    kind, x = best
    s = R.summary(next(d for k, _, d in scored if k == kind))
    why = (f"on the last {s['n']} trades it would have made {s['gain']:+.2f}R more each" if s["n"]
           else "no finished trades yet: letting winners run is tried first")  # fmt: skip
    await pool.execute(
        "INSERT INTO evolve_trials (strategy, kind, before, after, note, started_at)"
        " VALUES ($1, $2, $3::jsonb, $4::jsonb, $5, $6) ON CONFLICT DO NOTHING",
        strategy, kind, json.dumps(cur), json.dumps(x), why, now,
    )  # fmt: skip
    return f"{name}: now testing '{words(kind, x)}' ({why})"


async def _tell(bus: Any, t: Any, title: str, note: str) -> None:
    if bus is None:
        return
    from engine.common.trading.streams import ALERTS

    await bus.publish_json(ALERTS, "jarvis.evolve", {
        "severity": "info", "agent": f"evolve:{t['id']}:{t['status']}", "title": title,
        "note": note})  # fmt: skip


async def maybe_run(pool: Any, bus: Any, now: datetime) -> str | None:
    """The daily step, once a day while the switch is on. None when there is nothing to do."""
    got = await pool.fetchval(
        "UPDATE evolve_switch SET ran_day = $1 WHERE id = 1 AND enabled"
        " AND ran_day IS DISTINCT FROM $1 RETURNING 1",
        now.astimezone(UTC).date(),
    )
    if got is None:
        return None
    note = "\n".join([await step(pool, bus, s, now) for s in BOTS])
    await pool.execute("UPDATE evolve_switch SET note = $1 WHERE id = 1 AND enabled", note)
    return note


# ---------------------------------------------------------------- shown to the owner and Jarvis


async def board(pool: Any) -> dict[str, Any]:
    sw = await pool.fetchrow("SELECT * FROM evolve_switch WHERE id = 1")
    rows = await pool.fetch("SELECT * FROM evolve_trials ORDER BY id DESC LIMIT 30")
    bots = []
    now_: dict[str, R.Exits] = {}
    for s in BOTS:
        x = now_[s] = await exits_of(pool, s)
        t = next((r for r in rows if r["strategy"] == s and r["status"] in ACTIVE), None)
        res = _load(t["result"]) if t else None
        bots.append({
            "strategy": s, "name": strategy_name(s),
            "exits": [words(k + ("+" if x[k] > R.BASE[k] else "-"), x) for k in R.STEPS
                      if x[k] != R.BASE[k]],
            "trial": {
                "what": words(t["kind"], _load(t["after"])), "phase": t["status"],
                "since": t["kept_at"] or t["started_at"], "done": res["n"] if res else 0,
                "need": R.FIRST if t["status"] == "testing" else R.WATCH,
                "gain": res["gain"] if res and res["n"] else None, "why": t["note"],
            } if t else None,
        })  # fmt: skip
    return {
        "on": sw["enabled"], "changed_at": sw["changed_at"], "ran": sw["ran_day"],
        "note": sw["note"], "bots": bots,
        "history": [
            {"id": r["id"], "ts": r["decided_at"] or r["kept_at"], "status": r["status"],
             "name": strategy_name(r["strategy"]), "what": words(r["kind"], _load(r["after"])),
             "note": r["note"],
             "can_undo": r["status"] in ("watching", "good")
             and now_.get(r["strategy"]) == _load(r["after"])}
            for r in rows if r["status"] != "testing"
        ],
    }  # fmt: skip


def text(b: dict[str, Any]) -> str:
    """For Jarvis."""
    if not b["on"]:
        head = ("Self-improvement is OFF: the paper bots use their own exits. Only the owner"
                " switches it on (Weekly review page, or your propose card).")  # fmt: skip
    else:
        head = f"Self-improvement is ON (paper only) since {b['changed_at']:%d %b}."
    lines = [head]
    for x in b["bots"]:
        t = x["trial"]
        line = f"- {x['name']}: exits " + (", ".join(x["exits"]) or "its own")
        if t:
            line += f"; {t['phase']} '{t['what']}': {t['done']} of {t['need']} new trades"
            if t["gain"] is not None:
                line += f", {t['gain']:+.2f}R a trade against the old exits"
        lines.append(line)
    lines += [f"- {h['name']}, '{h['what']}': {h['status']}, {h['note']}" for h in b["history"][:8]]
    lines.append(
        "Rules it cannot change: a stop on every trade that only moves toward profit, no size"
        " changes, one change at a time, 20 to 40 new trades to decide. Never live."
    )
    return "\n".join(lines)

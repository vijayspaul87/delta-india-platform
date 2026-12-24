"""The weekly tune-up: every strategy re-tested on recent candles, and the alert kinds re-judged
from their graded calls. It learns; the owner decides.

Strategies (engine/strategies/registry.py SCHEMAS): the settings now are backtested on the
last DAYS of 1m candles, then one knob at a time is moved (exits: trail, break-even, fixed
target; entries: value-area filter, strong close). A variant wins only when it has at least
MIN_TRADES trades, beats the settings now by at least MIN_GAIN R per trade after fees, beats
them in BOTH halves of the window (not one lucky stretch), and does not deepen the drawdown by
more than a quarter. It must then also beat them on OLDER prices, up to OLD_DAYS back, which the
search never saw (`check_older`): settings that only fit the last months lose on the rest
(docs/strategies/quality_book.md). The best winner goes to the owner as a Jarvis card (kind
strategy_params) with the before / after numbers; approving saves it through the Strategies
route (step-up when the strategy trades). One knob a week: small, checked steps, not a re-fit of
everything.

Alert kinds (engine/analysis/verdict.py): a kind whose BUY / SELL calls rarely reach 2R is
doubted at once (its calls become WAIT: less risk, undo on the Jarvis screen); a doubted kind
whose ideas have worked since is proposed for trust again (a card).

Rules only, no AI; runs in the setups agent on Sundays (after the autopilot's nightly review)
and by hand: `bash scripts/server.sh strategy-tuneup`.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import longcheck, verdict
from engine.backtest.report import stats
from engine.backtest.sim import Costs, sim_config, simulate
from engine.common.trading.streams import ALERTS
from engine.strategies.data import load_1m, load_resampled
from engine.strategies.mtf import MtfParams, evaluate
from engine.strategies.registry import SCHEMAS, strategy_name
from engine.strategies.ta import Bar, resample

log = logging.getLogger(__name__)

DAYS = 180  # the window tested (plus the indicators' warm-up before it)
WARM_DAYS = 40
OLD_DAYS = 730  # how far back the check on older prices goes (before the window tested)
MIN_DAYS = 60  # less history than this (after the warm-up): not tested
MIN_TRADES = 30
MIN_GAIN = 0.05  # R per trade, after fees
DD_SLACK = 1.25  # a winner's drawdown may be at most this x the settings now (+1 point)
WEEKDAY, AT_UTC = 5, (19, 0)  # Saturday 19:00 UTC = Sunday 00:30 IST, after the autopilot review

# knob -> values tried; exit knobs re-run the simulator only, entry knobs the signals too
EXIT_KNOBS: dict[str, list[Any]] = {
    "trail_atr": [6.0, 8.0, 10.0, 12.0, 14.0],
    "breakeven_r": [0.0, 1.0, 1.5, 2.0, 3.0],
    "rr": [0.0, 2.0, 3.0, 4.0],
}
ENTRY_KNOBS: dict[str, list[Any]] = {
    "value_area_days": [0, 2, 3, 5],
    "strong_close": [True, False],
}
WORDS = {
    "trail_atr": "trailing stop (ATR)",
    "breakeven_r": "stop to break-even after (R)",
    "rr": "fixed target (R)",
    "value_area_days": "value-area filter (days)",
    "strong_close": "strong rejection close",
}


def _halves(trades: list[Any], split: int, equity: float) -> dict[str, Any]:
    first = [t for t in trades if t.entry_time < split]
    second = [t for t in trades if t.entry_time >= split]
    return {
        "all": stats(trades, equity),
        "first": stats(first, equity)["avg_r"],
        "second": stats(second, equity)["avg_r"],
    }


def _valid(p: MtfParams) -> bool:
    return not (p.trail_atr == 0 and p.rr == 0)  # some exit besides the trend turning


def passes(base: dict[str, Any], r: dict[str, Any]) -> bool:
    """Is variant `r` good enough to replace `base`: enough trades, a real gain, better in both
    halves, drawdown not much deeper. The one rule for the weekly cards and the paper tuner."""
    b = base["all"]
    return bool(
        r["trades"] >= MIN_TRADES
        and r["gain"] >= MIN_GAIN
        and r["first"] > base["first"]
        and r["second"] > base["second"]
        and r["max_dd_pct"] <= b["max_dd_pct"] * DD_SLACK + 1
    )


def row(base: dict[str, Any], r: dict[str, Any]) -> dict[str, Any]:
    """A backtest's numbers next to `base`, as `passes` reads them."""
    a = r["all"]
    return {"gain": round(a["avg_r"] - base["all"]["avg_r"], 3), "trades": a["trades"],
            "avg_r": a["avg_r"], "first": r["first"], "second": r["second"],
            "max_dd_pct": a["max_dd_pct"]}  # fmt: skip


def _runner(one_min: list[Bar], p: MtfParams, start: int) -> Callable[[MtfParams], dict[str, Any]]:
    """Backtests of `p` and its one-knob variants (same timeframes) on `one_min`."""
    ltf = resample(one_min, p.ltf_minutes)
    if ltf and ltf[-1].time + p.ltf_minutes * 60 > one_min[-1].time + 60:
        ltf = ltf[:-1]  # the unfinished last bar
    htf = resample(one_min, p.htf_minutes)
    zone = resample(one_min, p.zone_minutes) if p.zone_minutes else None
    return _bars_runner(ltf, htf, zone, start, one_min[-1].time)


def _bars_runner(ltf: list[Bar], htf: list[Bar], zone: list[Bar] | None, start: int,
                 end: int) -> Callable[[MtfParams], dict[str, Any]]:  # fmt: skip
    split = start + (end - start) // 2
    evs: dict[tuple[Any, ...], Any] = {}

    def run(q: MtfParams) -> dict[str, Any]:
        key = (q.value_area_days, q.strong_close)
        if key not in evs:
            evs[key] = evaluate(ltf, htf, q, zone)
        cfg = sim_config(q, risk_pct=1.0, costs=Costs())
        res = simulate(ltf, evs[key], cfg)
        trades = [t for t in res.trades if t.entry_time >= start]
        return _halves(trades, split, res.start_equity)

    return run


def measure(one_min: list[Bar], p: MtfParams, start: int) -> dict[str, Any]:
    """Backtest one set of settings: {all, first, second}."""
    return _runner(one_min, p, start)(p)


def tune(one_min: list[Bar], p: MtfParams, start: int) -> dict[str, Any]:
    """Backtest `p` and its one-knob variants on `one_min` (warm-up included); trades from
    `start` on count. Returns base, every variant tried and the best winner (or None)."""
    run = _runner(one_min, p, start)
    base = run(p)
    tried, best = [], None
    for knob, values in (*EXIT_KNOBS.items(), *ENTRY_KNOBS.items()):
        now = getattr(p, knob)
        for v in values:
            if v == now:
                continue
            q = replace(p, **{knob: v})
            if not _valid(q):
                continue
            t = {"knob": knob, "from": now, "to": v, **row(base, run(q))}
            t["ok"] = passes(base, t)
            tried.append(t)
            if t["ok"] and (best is None or t["gain"] > best["gain"]):
                best = t
    return {"base": base, "tried": tried, "best": best}


def _frames(p: MtfParams) -> tuple[int, int, int]:
    return p.ltf_minutes, p.htf_minutes, p.zone_minutes or 0


async def load_older(
    pool: Any, symbol: str, p: MtfParams, until: int, now: datetime
) -> tuple[Callable[[MtfParams], dict[str, Any]] | None, int]:
    """(backtests on the prices before `until`, days covered): from OLD_DAYS back, or as far as
    the candles go. None with less than MIN_DAYS."""
    end = datetime.fromtimestamp(until, UTC)
    since = now - timedelta(days=OLD_DAYS + WARM_DAYS)
    first, bars = await load_resampled(pool, symbol, since, end, [m for m in _frames(p) if m])
    if first is None:
        return None, 0
    start = first + WARM_DAYS * 86400
    span = (until - start) // 86400
    if span < MIN_DAYS:
        return None, max(0, span)
    zone = bars[p.zone_minutes] if p.zone_minutes else None
    return _bars_runner(bars[p.ltf_minutes], bars[p.htf_minutes], zone, start, until), span


async def older_result(
    pool: Any, symbol: str, p: MtfParams, until: int, now: datetime
) -> dict[str, Any]:
    """`p` itself on the prices before `until` (longcheck.py): {days: 0} without enough candles."""
    run, days = await load_older(pool, symbol, p, until, now)
    if run is None:
        return {"days": 0}
    a = (await asyncio.to_thread(run, p))["all"]
    return {"days": days} | {k: a[k] for k in ("trades", "avg_r", "max_dd_pct")}


async def check_older(
    pool: Any, symbol: str, p: MtfParams, variants: list[MtfParams], until: int, now: datetime
) -> list[dict[str, Any]]:
    """`p` against each variant on the prices before `until`: {ok, days, avg_r, base_avg_r,
    trades, why}. Not enough older candles or trades is never a pass."""
    run, days = await load_older(pool, symbol, p, until, now)
    out = []
    for q in variants:
        mine, theirs = run, run
        if run is not None and _frames(q) != _frames(p):  # copy to live can change timeframes
            theirs, _ = await load_older(pool, symbol, q, until, now)
        if mine is None or theirs is None:
            why = (
                f"it cannot be checked on older prices: only {days} days of older {symbol} candles"
                f" (needs {MIN_DAYS}; run bash scripts/server.sh history"
                f" {OLD_DAYS + WARM_DAYS})"
            )
            out.append({"ok": False, "days": days, "missing": True, "why": why})
            continue
        base = await asyncio.to_thread(mine, p)
        r = row(base, await asyncio.to_thread(theirs, q))
        b = base["all"]
        few = min(r["trades"], b["trades"]) < MIN_TRADES
        deep = r["max_dd_pct"] > b["max_dd_pct"] * DD_SLACK + 1
        numbers = f"{r['avg_r']:+.2f}R vs {b['avg_r']:+.2f}R now, {r['trades']} trades"
        ok = False
        if few:
            why = f"too few trades on the {days} days before ({r['trades']})"
        elif r["gain"] < MIN_GAIN:
            why = f"it did not clearly help on the {days} days before ({numbers})"
        elif deep:
            why = (
                f"its drawdown was much deeper on the {days} days before"
                f" ({r['max_dd_pct']:.1f}% vs {b['max_dd_pct']:.1f}%)"
            )
        else:
            ok, why = True, f"on the {days} days before: {numbers}"
        out.append({"ok": ok, "days": days, "missing": False, "avg_r": r["avg_r"],
                    "base_avg_r": b["avg_r"], "trades": r["trades"], "why": why})  # fmt: skip
    return out


async def first_that_holds(
    pool: Any, symbol: str, p: MtfParams, winners: list[dict[str, Any]], until: int, now: datetime
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """(the best of `winners` that also beats `p` on older prices, with its numbers; else the
    best one that was refused). `winners`: variants that passed the window tested."""
    if not winners:
        return None, None
    winners = sorted(winners, key=lambda r: -r["gain"])
    olds = await check_older(
        pool, symbol, p, [replace(p, **{w["knob"]: w["to"]}) for w in winners], until, now
    )
    done = [w | {"older": o} for w, o in zip(winners, olds, strict=True)]
    return next((w for w in done if w["older"]["ok"]), None), done[0]


def refused(w: dict[str, Any], days: int) -> str:
    """Why the best variant of the window was not taken, in words."""
    return (
        f"{WORDS[w['knob']]} {_fmt(w['from'])} -> {_fmt(w['to'])} looked better on the last"
        f" {days} days, but {w['older']['why']}: not taken"
    )


def _saved_params(name: str, raw: Any) -> MtfParams:
    defaults = SCHEMAS[name][1]
    saved = json.loads(raw) if isinstance(raw, str | bytes) else dict(raw or {})
    return MtfParams.from_params({**defaults, **{k: v for k, v in saved.items() if k in defaults}})


def _fmt(v: Any) -> str:
    return ("on" if v else "off") if isinstance(v, bool) else f"{v:g}"


def explain(name: str, res: dict[str, Any], days: int) -> tuple[str, str]:
    """(card title, why with the numbers) for a winner."""
    b, w = res["base"], res["best"]
    title = f"Tune {strategy_name(name)}: {WORDS[w['knob']]} {_fmt(w['from'])} -> {_fmt(w['to'])}"
    why = (
        f"Last {days} days: {w['avg_r']:+.2f}R per trade vs {b['all']['avg_r']:+.2f}R now"
        f" ({w['trades']} vs {b['all']['trades']} trades); better in both halves"
        f" ({w['first']:+.2f} / {w['second']:+.2f} vs {b['first']:+.2f} / {b['second']:+.2f});"
        f" drawdown {w['max_dd_pct']:.1f}% vs {b['all']['max_dd_pct']:.1f}%."
        + (f" It also held {w['older']['why']}." if w.get("older") else "")
        + " Past results, after fees; one setting at a time."
    )
    return title, why


async def _propose(pool: Any, bus: Any, kind: str, key: str, args: dict[str, Any], title: str,
                   why: str, evidence: str) -> int | None:  # fmt: skip
    """A Jarvis card for the owner (one pending per kind and key), with an alert."""
    pid = await pool.fetchval(
        "INSERT INTO jarvis_proposals (kind, symbol, args, title, why, evidence, expires_at)"
        " VALUES ($1, $2, $3::jsonb, $4, $5, $6, now() + interval '7 days')"
        " ON CONFLICT DO NOTHING RETURNING id",
        kind, key, json.dumps(args), title, why, evidence[:1000],
    )  # fmt: skip
    if pid is not None and bus is not None:
        await bus.publish_json(ALERTS, "jarvis.proposal", {
            "severity": "important", "agent": f"jarvis:proposal:{pid}",
            "title": f"JARVIS proposes: {title}", "note": f"{why}\n\nApprove or reject on the"
            " Jarvis screen (Needs you).", "proposal": pid})  # fmt: skip
    return int(pid) if pid is not None else None


async def load_window(
    pool: Any, symbol: str, now: datetime, days: int
) -> tuple[list[Bar], int, int]:
    """(1m candles with the warm-up, days tested, epoch second the test starts): the window
    shrinks to the history there is."""
    one_min = await load_1m(pool, symbol, now - timedelta(days=days + WARM_DAYS), mark=False)
    one_min = [b for b in one_min if b.time < now.timestamp()]
    have = (now.timestamp() - one_min[0].time) / 86400 - WARM_DAYS if one_min else 0
    span = int(min(days, have))
    return one_min, span, int((now - timedelta(days=span)).timestamp())


async def tune_strategies(
    pool: Any,
    bus: Any = None,
    now: datetime | None = None,
    days: int = DAYS,
    symbol: str | None = None,
) -> list[dict[str, Any]]:
    """Every strategy with a settings form: test, store, propose the winner. With less history
    than `days` (+ warm-up) the window shrinks to what there is, down to MIN_DAYS."""
    now = now or datetime.now(UTC)
    out = []
    saved = {
        r["name"]: r["params"] for r in await pool.fetch("SELECT name, params FROM strategies")
    }
    for name in SCHEMAS:
        p = _saved_params(name, saved.get(name))
        sym = symbol or p.symbol
        one_min, span, start = await load_window(pool, sym, now, days)
        row: dict[str, Any] = {"strategy": name, "symbol": sym, "best": None, "proposal": None}
        res: dict[str, Any] = {"base": {}, "tried": [], "best": None}
        if span < MIN_DAYS:
            row |= {"verdict": "no_data",
                    "note": f"needs {MIN_DAYS + WARM_DAYS} days of {sym} candles"}  # fmt: skip
        else:
            res = await asyncio.to_thread(tune, one_min, p, start)
            res["base"] |= {"tested": longcheck.key(p), "older": await older_result(
                pool, sym, p, start, now)}  # fmt: skip
            n = res["base"]["all"]["trades"]
            ok = [r for r in res["tried"] if r["ok"]] if n >= MIN_TRADES else []
            res["best"], no = await first_that_holds(pool, sym, p, ok, start, now)
            if n < MIN_TRADES:
                row |= {"verdict": "too_few", "note": f"only {n} trades in {span} days"}
            elif res["best"] is None and no is not None:
                row |= {"verdict": "no_data" if no["older"]["missing"] else "keep",
                        "note": refused(no, span)}  # fmt: skip
            elif res["best"] is None:
                row |= {"verdict": "keep", "note": "no setting beat the current ones in both"
                        f" halves ({res['base']['all']['avg_r']:+.2f}R per trade now)"}  # fmt: skip
            else:
                title, why = explain(name, res, span)
                w = res["best"]
                pid = await _propose(pool, bus, "strategy_params", name, {w["knob"]: w["to"]},
                                     title, why, json.dumps(w))  # fmt: skip
                row |= {"verdict": "proposed", "note": why, "best": w, "proposal": pid}
        days_used = span
        await pool.execute(
            "INSERT INTO strategy_tuneups (strategy, days, base, best, tried, verdict, note,"
            " proposal_id) VALUES ($1, $2, $3::jsonb, $4::jsonb, $5::jsonb, $6, $7, $8)",
            name, days_used, json.dumps(res["base"]), json.dumps(row["best"]),
            json.dumps(res["tried"]), row["verdict"], row["note"], row["proposal"],
        )  # fmt: skip
        out.append(row)
    return out


async def tune_alerts(pool: Any, bus: Any = None) -> list[dict[str, Any]]:
    """Doubt the alert kinds that have not worked (at once, undoable); propose trusting again
    the doubted ones whose ideas worked since."""
    rows = await verdict.scorecard(pool, 60)
    changes = verdict.trust_changes(rows, await verdict.since_doubt(pool))
    for ch in changes:
        if not ch["trusted"]:
            await pool.execute(
                "INSERT INTO alert_trust (source, trusted, why, updated_by) VALUES ($1, false,"
                " $2, 'tune-up') ON CONFLICT (source) DO UPDATE SET trusted = false, why = $2,"
                " updated_at = now(), updated_by = 'tune-up'",
                ch["source"], ch["why"],
            )  # fmt: skip
            await pool.execute(
                "INSERT INTO jarvis_changes (tool, symbol, summary, before, after) VALUES"
                " ('doubt_alert_kind', $1, $2, '{\"trusted\": true}'::jsonb,"
                " '{\"trusted\": false}'::jsonb)",
                ch["source"], f"tune-up: {ch['source']} calls now say WAIT ({ch['why']})",
            )  # fmt: skip
            if bus is not None:
                await bus.publish_json(ALERTS, "jarvis.act", {
                    "severity": "info", "agent": f"tuneup:doubt:{ch['source']}",
                    "title": f"Tune-up: {ch['source']} alerts now say WAIT",
                    "note": f"{ch['why']}. Their ideas are still graded; trusting them again is"
                    " proposed when they work. Undo: the Jarvis screen."})  # fmt: skip
        else:
            ch["proposal"] = await _propose(
                pool, bus, "alert_trust", ch["source"], {"trusted": True},
                f"Trust {ch['source']} alerts again (BUY / SELL calls back)", ch["why"], ch["why"],
            )  # fmt: skip
    return changes


async def weekly(pool: Any, bus: Any = None) -> str:
    """Both, and the summary posted to the alerts."""
    lines = ["**Strategies** (last 180 days, then checked on older prices; one setting at a time):"]
    for r in await tune_strategies(pool, bus):
        icon = {"proposed": "💡", "keep": "✅", "too_few": "⏳", "no_data": "⚠️"}[r["verdict"]]
        lines.append(f"{icon} {strategy_name(r['strategy'])}: {r['note']}")
    bad = longcheck.warnings(await longcheck.latest(pool))
    if bad:
        lines.insert(0, "🔴 **Trading real money, but lost on older prices** (pause it on the"
                     " Strategies page if you do not trust it):\n" + "\n".join(bad))  # fmt: skip
    ch = await tune_alerts(pool, bus)
    lines.append("**Alert kinds:** " + ("; ".join(
        f"{c['source']} {'doubted (calls say WAIT)' if not c['trusted'] else 'proposed for trust'}"
        for c in ch) or "no change"))  # fmt: skip
    from engine.analysis import papertuner

    n = len([r for r in await papertuner.changes(pool, 7) if not r["undone"]])
    lines.append(f"**Paper settings changed this week:** {n}. Review them, and any suggestion"
                 " for the live settings, on the app's Weekly review page.")  # fmt: skip
    text = "\n".join(lines)
    if bus is not None:
        await bus.publish_json(ALERTS, "tuneup.weekly", {
            "severity": "important" if bad else "info",
            "agent": f"tuneup:{datetime.now(UTC):%Y-%W}",
            "title": "Weekly tune-up: strategies and alerts", "body": text})  # fmt: skip
    return text


def latest_text(rows: list[Any], doubted: dict[str, str]) -> str:
    """The latest tune-up per strategy and the doubted alert kinds, for Jarvis."""
    lines = []
    for r in rows:
        lines.append(f"- {r['ts']:%d %b} {r['strategy']}: {r['verdict']}: {r['note']}"
                     + (f" (card #{r['proposal_id']})" if r["proposal_id"] else ""))  # fmt: skip
    lines = lines or ["- no tune-up yet (Sundays 00:30 IST, or server.sh strategy-tuneup)"]
    lines.append("Doubted alert kinds (calls say WAIT): " + (
        "; ".join(f"{k} ({v})" for k, v in doubted.items()) or "none"))  # fmt: skip
    return "\n".join(lines)


async def main() -> None:  # pragma: no cover - server.sh strategy-tuneup
    from engine.common.bus import RedisBus
    from engine.common.config import get_settings
    from engine.common.db import connect_pool

    s = get_settings()
    pool = await connect_pool(s.postgres_dsn, max_size=2)
    bus = RedisBus.from_url(s.redis_url)
    print(await weekly(pool, bus))
    await pool.close()


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(main())

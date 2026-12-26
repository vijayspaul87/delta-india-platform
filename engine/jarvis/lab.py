"""Jarvis's backtest lab: every strategy we have, tested by one command or one sentence.

"Backtest everything" (Jarvis's backtest_all tool, the Jarvis screen, or voice through Jarvis)
queues a run in jarvis_backtests. The jarvis agent runs it in a separate process
(`python -m engine.jarvis.lab <id>`, so a long run never stalls Jarvis), then says the result
aloud in the app and posts it to Mattermost.

A run tests, on each symbol (BTCUSD, XAUTUSD):
  - the four bot strategies with their SAVED settings (mtf_trend, ob_bands, ob_zones_7m,
    ob_zones_tp; engine/backtest/run.py, Delta's fees + GST and slippage);
  - the autopilot's two setups with its current exits (engine/autopilot/pullback.py history);
  - FRVP POC retests (2R, stop to entry at +1R; engine/scripts/frvp_backtest.py);
  - smart money signals on 15m, 1h and 4h, and 1h with the 4h trend (engine/analysis/smc.py),
    traded like the idea alerts;
  - the bot's idea strategies, as it paper-trades them: Confluence (30m, 2R), Confluence
    STRONG, and the missed ideas (near miss, trend reversal, retest, false break). The live
    alert code (obsignals.signals_from) is replayed on a rolling window every 5 days, and each
    idea is traded like the bot's paper trade (its stop, a 2R target, on 1m candles).
over Bybit history (years: BYBIT:<symbol>, loaded by `server.sh bybit-load` and checked against
Delta by `bybit-check`) or Delta's own stored candles (mark price when stored). Each result is
R per trade after fees and gets a verdict by fixed rules (no AI): promising, not proven,
losing, too few trades. Read-only: nothing here places orders or changes a strategy.
"""

from __future__ import annotations

import asyncio
import logging
import sys
from datetime import UTC, datetime, timedelta
from typing import Any

from engine.analysis import widestop
from engine.analysis.club import club_filter
from engine.common import jsonx
from engine.jarvis.tools import SYMBOLS
from engine.strategies.registry import CLUB_STRATEGY, WIDE_STRATEGY

log = logging.getLogger("jarvis.lab")

SOURCES = ("bybit", "delta")
DEFAULT_DAYS = {"bybit": 730, "delta": 90}
MAX_DAYS = {"bybit": 1095, "delta": 730}  # Delta serves ~2 years of 1m (BTC)
MIN_DAYS = 7
COSTS_GST = 0.18  # as the simulator: GST on exchange fees
WARMUP_DAYS = 40  # the 4h EMA 200 and the zone indicators need ~33 days first
MIN_TRADES = 30
PROMISING_R, PROMISING_PF = 0.10, 1.3
VERDICTS = ("promising", "not proven", "too few trades", "losing", "no data")
# the bot's idea strategies (paper-traded live from the OB zones alerts): replayed here
IDEAS = {"confluence": "confluence", "confluence_strong": "confluence_strong",
         "filtered": "missed_near", "reversal": "missed_reversal", "retest": "missed_retest",
         "failed": "missed_failed"}  # fmt: skip
IDEA_STEP_DAYS = 5  # the live signals look at the last 400 30m candles (~8 days)
IDEA_MAX_HOLD_DAYS = 30
IDEA_BE_R = 0.8  # as engine/agents/setups/bot.py
# smart money signals (engine/analysis/smc.py) per timeframe, traded like the idea alerts (their
# stop, 2R, stop to entry at +0.8R): name -> (candle minutes, only with the 4h trend)
SMC = {"smc_15m": (15, False), "smc_60m": (60, False), "smc_240m": (240, False),
       "smc_60m_trend": (60, True)}  # fmt: skip
AUTOPILOT = {"pullback": "Autopilot: pullback in the 4h trend",
             "countertrend": "Autopilot: counter-trend at a key level"}  # fmt: skip


def verdict(trades: int, avg_r: float | None, pf: float | None, h1: float, h2: float) -> str:
    """Fixed rules, after fees: enough trades, earns, wins more than it loses, and both halves
    of the period are positive (not one lucky stretch)."""
    if trades < MIN_TRADES:
        return "too few trades"
    if avg_r is None or avg_r <= 0:
        return "losing"
    if avg_r >= PROMISING_R and (pf or 0) >= PROMISING_PF and h1 > 0 and h2 > 0:
        return "promising"
    return "not proven"


def result(strategy: str, label: str, symbol: str, rs: list[float]) -> dict[str, Any]:
    """One row from a list of R results in time order."""
    from engine.autopilot.review import halves, stats

    s = stats(rs)
    h1, h2 = halves(rs)
    return {
        "strategy": strategy, "label": label, "symbol": symbol, "trades": s["trades"],
        "avg_r": s["avg_r"], "win_rate": s["win_rate"], "pf": s["pf"], "total_r": s["total_r"],
        "max_dd_r": s["max_dd_r"], "h1": round(h1, 3), "h2": round(h2, 3),
        "verdict": verdict(s["trades"], s["avg_r"], s["pf"], h1, h2),
    }  # fmt: skip


def rank(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Best first: by verdict, then total R."""
    return sorted(rows, key=lambda r: (VERDICTS.index(r["verdict"]), -(r["total_r"] or 0)))


def _years(days: int) -> str:
    return f"{days / 365:g} years" if days >= 730 else f"{days} days"


def summary(rid: int, source: str, days: int, rows: list[dict[str, Any]]) -> str:
    """Plain words for the owner (spoken in the app, posted to Mattermost)."""
    where = "Bybit history" if source == "bybit" else "Delta's own candles"
    tested = [r for r in rows if r["verdict"] != "no data"]
    head = (f"Backtest #{rid}: {len(tested)} strategy runs on {_years(days)} of {where},"
            " R per trade after fees.")  # fmt: skip
    if not tested:
        return head + " No data to test on: load history first (bybit-load)."
    parts = [head]
    good = [r for r in tested if r["verdict"] == "promising"]
    if good:
        parts.append(f"Promising ({len(good)}): " + "; ".join(
            f"{r['label']} on {r['symbol']} {r['avg_r']:+.2f}R over {r['trades']} trades,"
            f" PF {r['pf']}" for r in good[:4]) + ".")  # fmt: skip
    else:
        parts.append("Nothing passed the bar yet (30+ trades, +0.10R, PF 1.3, both halves up).")
    counts = {v: sum(1 for r in tested if r["verdict"] == v) for v in VERDICTS[1:4]}
    parts.append(", ".join(f"{n} {v}" for v, n in counts.items() if n) + ".")
    worst = min(tested, key=lambda r: r["total_r"] or 0)
    if (worst["total_r"] or 0) < 0:
        parts.append(f"Worst: {worst['label']} on {worst['symbol']}, {worst['total_r']:+.1f}R.")
    return " ".join(parts)


def table(rows: list[dict[str, Any]]) -> str:
    """One line per result, for Jarvis to read."""
    out = []
    for r in rows:
        if r["verdict"] == "no data":
            out.append(f"{r['symbol']} {r['label']}: no data")
            continue
        out.append(
            f"{r['symbol']} {r['label']}: {r['verdict']}; {r['trades']} trades,"
            f" {(r['avg_r'] or 0):+.2f}R/trade, total {r['total_r']:+.1f}R, win"
            f" {r['win_rate'] or 0:.0f}%, PF {r['pf'] if r['pf'] is not None else '-'}, max"
            f" drawdown {r['max_dd_r']}R, halves {r['h1']:+.2f}/{r['h2']:+.2f}"
        )
    return "\n".join(out)


# --------------------------------------------------------------------------- the tests


def _mtf(one: list[Any], name: str, params: dict[str, Any], cv: float, start: int) -> list[float]:
    from engine.backtest.run import run_backtest
    from engine.strategies.mtf import MtfParams

    out = run_backtest(one, MtfParams.from_params(params), risk_pct=1.0, contract_value=cv)
    return [float(t["r"]) for t in out["trades"] if t["entry_time"] >= start]


def _autopilot(one: list[Any], sym: str, exits: Any, info: dict[str, float],
               days: int) -> dict[str, list[float]]:  # fmt: skip
    from engine.autopilot.profiles import PROFILES
    from engine.autopilot.pullback import history

    return history(one, PROFILES[sym], exits, info["tick"], info["taker"], days=days)


def _frvp(one: list[Any], cv: float, start: int) -> list[float]:
    from engine.backtest.sim import Costs, SimConfig, simulate
    from engine.scripts.frvp_backtest import ideas
    from engine.strategies.mtf import Evaluation, Signal

    ltf, ev, found = ideas(one, 7, start)
    by_time = {b.time: i for i, b in enumerate(ltf)}
    sig: list[Signal | None] = [None] * len(ltf)
    for x in found:
        i = by_time.get(int(x["time"]))
        if i is not None:
            sig[i] = Signal(i, 1 if x["side"] == "buy" else -1, "frvp_poc", float(x["stop"]), 0.0,
                            float(x["entry"]))  # fmt: skip
    cfg = SimConfig(rr=2.0, breakeven_r=1.0, trail_atr=0.0, exit_on_htf_flip=False,
                    max_hold_bars=480, costs=Costs(contract_value=cv))  # fmt: skip
    res = simulate(ltf, Evaluation(ev.htf_trend, sig, ev.atr), cfg)
    return [float(t.r) for t in sorted(res.trades, key=lambda t: t.entry_time)]


def idea_signals(one: list[Any], minutes: int, start: int,
                 step_days: int = IDEA_STEP_DAYS) -> list[dict[str, Any]]:  # fmt: skip
    """Every idea alert the setups agent would have sent from `start` on, replayed: the live
    code (signals_from) on a rolling window of candles ending every `step_days`, keeping the
    signals that closed in that step. A confluence idea is STRONG as the live alert decides it,
    from the signals known by its close."""
    import bisect

    from engine.agents.setups import is_strong
    from engine.analysis.obsignals import WARMUP_DAYS as OB_WARMUP
    from engine.analysis.obsignals import signals_from

    times = [b.time for b in one]
    seen: set[tuple[str, int, str]] = set()
    out: list[dict[str, Any]] = []
    t, end, step = start, one[-1].time + 60, step_days * 86400
    while t < end:
        hi = t + step if end - (t + step) >= 86400 else end  # no sliver of a last step
        j = bisect.bisect_left(times, hi)
        i0 = bisect.bisect_left(times, hi - (OB_WARMUP + step_days + 1) * 86400)
        win = one[i0:j]
        if len(win) >= 1440 * 30:
            sigs = signals_from(win, minutes, step_days + 1)["signals"]
            for x in sigs:
                key = (str(x.get("status", "idea")), int(x["time"]), str(x["side"]))
                if not t <= x["close_time"] < hi or key in seen:
                    continue
                seen.add(key)
                known = [o for o in sigs if o["close_time"] <= x["close_time"]]
                out.append({**x, "strong": key[0] == "confluence" and is_strong(x, known)})
        t = hi
    return sorted(out, key=lambda x: int(x["close_time"]))


def idea_trades(one: list[Any], sigs: list[dict[str, Any]], status: str, strong: bool,
                info: dict[str, float]) -> list[float]:  # fmt: skip
    """R per trade of one idea strategy, as the bot paper-trades it: entry the alert's close,
    its stop, a 2R target, the stop to entry at +0.8R, on 1m candles (the stop wins a candle
    touching both), taker in,
    maker at the target, taker at the stop, GST on fees; one open at a time."""
    import bisect

    times = [b.time for b in one]
    rate = 1 + COSTS_GST
    rs: list[float] = []
    free_at = 0
    for x in sigs:
        if x.get("status", "idea") != status or (strong and not x.get("strong")):
            continue
        if not x.get("stop") or not x.get("target_2r") or x["close_time"] < free_at:
            continue
        entry, sl, tp = float(x["entry"]), float(x["stop"]), float(x["target_2r"])
        risk = abs(entry - sl)
        if risk <= 0:
            continue
        d = 1 if x["side"] == "buy" else -1
        i = bisect.bisect_left(times, int(x["close_time"]))
        last = bisect.bisect_left(times, int(x["close_time"]) + IDEA_MAX_HOLD_DAYS * 86400)
        hit: tuple[float, bool] | None = None
        trigger = entry + d * IDEA_BE_R * risk  # then the stop goes to entry, as the bot does
        for b in one[i:last]:
            if (b.low <= sl) if d == 1 else (b.high >= sl):
                hit = (sl, False)
            elif (b.high >= tp) if d == 1 else (b.low <= tp):
                hit = (tp, True)
            if hit:
                free_at = b.time + 60
                break
            if (b.high >= trigger) if d == 1 else (b.low <= trigger):
                sl = entry
        if hit is None:
            if last >= len(one):
                break  # still open at the end of the data
            hit, free_at = (one[last - 1].close, False), one[last - 1].time + 60
        px, at_tp = hit
        fees = (entry * info["taker"] + px * (info["maker"] if at_tp else info["taker"])) * rate
        rs.append(round((d * (px - entry) - fees) / risk, 4))
    return rs


def _ideas(one: list[Any], start: int, info: dict[str, float],
           minutes: int) -> dict[str, list[float]]:  # fmt: skip
    sigs = idea_signals(one, minutes, start)
    out = {}
    for status, name in IDEAS.items():
        strong = name == "confluence_strong"
        out[name] = idea_trades(one, sigs, "confluence" if strong else status, strong, info)
    out[CLUB_STRATEGY] = idea_trades(one, club_filter(one, sigs), "confluence", False, info)
    out[WIDE_STRATEGY] = widestop.trades(one, sigs, info)
    return out


def smc_trades(one: list[Any], start: int, info: dict[str, float]) -> dict[str, list[float]]:
    """R per trade of each smart money row: the signals the live code finds bar by bar (decided
    at each bar's close), traded as an idea alert is (idea_trades)."""
    from engine.analysis.smc import analyse, trend_4h
    from engine.strategies.ta import resample

    trend = trend_4h(one)
    by_m: dict[int, list[dict[str, Any]]] = {}
    out = {}
    for name, (m, with_trend) in SMC.items():
        if m not in by_m:
            sigs = analyse(resample(one, m), m).signals
            by_m[m] = [{**x, "status": "smc"} for x in sigs if x["close_time"] >= start]
        sigs = by_m[m]
        if with_trend:
            sigs = [
                x for x in sigs if trend(int(x["close_time"])) == (1 if x["side"] == "buy" else -1)
            ]
        out[name] = idea_trades(one, sigs, "smc", False, info)
    return out


async def _saved(pool: Any, name: str) -> dict[str, Any]:
    from engine.strategies.registry import SCHEMAS

    defaults = SCHEMAS[name][1]
    raw = await pool.fetchval("SELECT params FROM strategies WHERE name = $1", name)
    saved = jsonx.loads(raw) if isinstance(raw, str | bytes) else (raw or {})
    return {**defaults, **{k: v for k, v in dict(saved).items() if k in defaults}}


def series(source: str, sym: str) -> str:
    from engine.scripts.bybit_history import proxy

    return proxy(sym) if source == "bybit" else sym


async def test_symbol(pool: Any, source: str, sym: str, days: int) -> list[dict[str, Any]]:
    from engine.analysis.obsignals import has_mark
    from engine.autopilot.data import product_info
    from engine.autopilot.profiles import PROFILES, Exits
    from engine.common.config import get_settings
    from engine.strategies.data import load_1m
    from engine.strategies.registry import SCHEMAS, strategy_name

    now = datetime.now(UTC)
    start = int((now - timedelta(days=days)).timestamp())
    mark = source == "delta" and await has_mark(pool, sym)
    one = await load_1m(pool, series(source, sym), now - timedelta(days=days + WARMUP_DAYS),
                        mark=mark)  # fmt: skip
    names = [*SCHEMAS, *AUTOPILOT, "frvp_poc", *IDEAS.values(), CLUB_STRATEGY, WIDE_STRATEGY, *SMC]
    if not one or (one[-1].time - one[0].time) < (WARMUP_DAYS + MIN_DAYS) * 86400:
        return [{"strategy": n, "label": AUTOPILOT.get(n) or strategy_name(n), "symbol": sym,
                 "trades": 0, "avg_r": None, "win_rate": None, "pf": None, "total_r": 0.0,
                 "max_dd_r": 0.0, "h1": 0.0, "h2": 0.0, "verdict": "no data"}
                for n in names]  # fmt: skip
    info = await product_info(pool, sym)
    rows = []
    for name in SCHEMAS:
        params = {**await _saved(pool, name), "symbol": sym}
        rs = await asyncio.to_thread(_mtf, one, name, params, info["cv"], start)
        rows.append(result(name, strategy_name(name), sym, rs))
    book = await pool.fetchrow("SELECT exits FROM autopilot_books WHERE symbol = $1", sym)
    ex_raw = book["exits"] if book else None
    ex_d = jsonx.loads(ex_raw) if isinstance(ex_raw, str | bytes) else ex_raw
    exits = Exits.from_dict(ex_d, PROFILES[sym].exits)
    ap = await asyncio.to_thread(_autopilot, one, sym, exits, info, days)
    for setup, label in AUTOPILOT.items():
        rows.append(result(f"autopilot:{setup}", label, sym, ap.get(setup, [])))
    rs = await asyncio.to_thread(_frvp, one, info["cv"], start)
    rows.append(result("frvp_poc", strategy_name("frvp_poc"), sym, rs))
    minutes = get_settings().ob_signal_minutes or 7
    ideas = await asyncio.to_thread(_ideas, one, start, info, minutes)
    for name, rs in ideas.items():
        rows.append(result(name, strategy_name(name), sym, rs))
    smc = await asyncio.to_thread(smc_trades, one, start, info)
    for name, rs in smc.items():
        rows.append(result(name, strategy_name(name), sym, rs))
    return rows


# --------------------------------------------------------------------------- queue and run


class Busy(Exception):
    pass


async def queue(pool: Any, by: str, source: str = "bybit", days: int | None = None,
                symbols: list[str] | None = None) -> tuple[int, str]:  # fmt: skip
    """Queue a run. Returns (id, a sentence for the owner). Raises ValueError for bad input or
    no data, Busy when a run is already waiting or running."""
    if source not in SOURCES:
        raise ValueError(f"source: one of {', '.join(SOURCES)}")
    days = int(days or DEFAULT_DAYS[source])
    if not MIN_DAYS <= days <= MAX_DAYS[source]:
        raise ValueError(f"days: {MIN_DAYS} to {MAX_DAYS[source]} on {source}")
    syms = [s.upper() for s in (symbols or SYMBOLS)]
    if not syms or any(s not in SYMBOLS for s in syms):
        raise ValueError(f"symbols: {', '.join(SYMBOLS)}")
    busy = await pool.fetchrow(
        "SELECT id, status, created_at FROM jarvis_backtests WHERE status IN ('queued',"
        " 'running') AND created_at > now() - interval '2 hours' ORDER BY id LIMIT 1"
    )
    if busy:
        raise Busy(f"Backtest #{busy['id']} is still {busy['status']}; wait for its result.")
    have = []
    load = {s: await missing_days(pool, s, days) for s in syms} if source == "bybit" else {}
    for s in syms:
        if load.get(s):
            have.append((s, days + WARMUP_DAYS))  # the run loads it first
            continue
        first = await pool.fetchval(
            "SELECT min(ts) FROM candles WHERE symbol = $1 AND resolution = '1m' AND NOT is_mark"
            if source == "bybit" else
            "SELECT min(ts) FROM candles WHERE symbol = $1 AND resolution = '1m'",
            series(source, s),
        )  # fmt: skip
        if first is not None:
            have.append((s, (datetime.now(UTC) - first).days))
    if not have:
        raise ValueError(f"No {source} history stored for {', '.join(syms)}: backfill candles"
                         " first (server.sh backfill).")  # fmt: skip
    rid = int(await pool.fetchval(
        "INSERT INTO jarvis_backtests (created_by, source, days, symbols) VALUES ($1, $2, $3, $4)"
        " RETURNING id", by, source, days, [s for s, _ in have]))  # fmt: skip
    short = [f"{s} (only {d} days stored)" for s, d in have if d < days + WARMUP_DAYS]
    where = "Bybit history" if source == "bybit" else "Delta's candles"
    msg = (f"Started backtest #{rid}: every strategy on {_years(days)} of {where} for"
           f" {', '.join(s for s, _ in have)}. It takes a few minutes; the result will be said"
           " aloud in the app and posted to Mattermost.")  # fmt: skip
    todo = {s: n for s, n in load.items() if n}
    if todo:
        mins = max(1, round(sum(n * LOAD_S.get(s, 3.0) for s, n in todo.items()) / 60))
        msg += (" First it loads missing Bybit history ("
                + ", ".join(f"{s}: {n} days" for s, n in todo.items())
                + f"), about {mins} min.")  # fmt: skip
    if short:
        msg += " Shorter history for " + ", ".join(short) + "."
    return rid, msg


LOAD_S = {"BTCUSD": 3.0, "XAUTUSD": 0.3}  # seconds per day of Bybit history (3 days at once)
GAP_DAYS = 3  # this many days missing is not worth a download (the newest file, a hole)


async def missing_days(pool: Any, sym: str, days: int) -> int:
    """Days of Bybit history a run of `days` still lacks (warm-up included); 0 when close
    enough. Bybit has gold only since 2025: a run then loads what there is."""
    from engine.scripts.bybit_history import proxy

    since = datetime.now(UTC) - timedelta(days=days + WARMUP_DAYS)
    have = await pool.fetchval(
        "SELECT count(DISTINCT (ts AT TIME ZONE 'UTC')::date) FROM candles WHERE symbol = $1"
        " AND resolution = '1m' AND NOT is_mark AND ts >= $2",
        proxy(sym), since,
    )  # fmt: skip
    gap = days + WARMUP_DAYS - int(have or 0)
    return gap if gap > GAP_DAYS else 0


async def fill_history(pool: Any, syms: list[str], days: int) -> None:
    """Download the missing Bybit days of a run (engine/scripts/bybit_history.py). What is
    stored already is still tested when the download fails."""
    from engine.scripts import bybit_history

    since = (datetime.now(UTC) - timedelta(days=days + WARMUP_DAYS)).date()
    need = [s for s in syms if await missing_days(pool, s, days)]
    if not need:
        return
    try:
        bad = await bybit_history.load(pool, need, since)
        if bad:
            log.warning("bybit history: %s days failed", bad)
    except Exception:
        log.exception("bybit history could not be loaded")


async def run(pool: Any, rid: int) -> str:
    """Run one queued backtest (in its own process) and store the result."""
    r = await pool.fetchrow(
        "UPDATE jarvis_backtests SET status = 'running', started_at = now() WHERE id = $1"
        " AND status IN ('queued', 'running') RETURNING *",
        rid,
    )
    if r is None:
        return "not queued"
    try:
        rows: list[dict[str, Any]] = []
        if r["source"] == "bybit":
            await fill_history(pool, list(r["symbols"]), int(r["days"]))
        for sym in r["symbols"]:
            rows += await test_symbol(pool, r["source"], sym, int(r["days"]))
        if all(x["verdict"] == "no data" for x in rows):  # never "done" with nothing tested
            raise RuntimeError(
                f"nothing was tested: no {r['source']} history for {', '.join(r['symbols'])}"
                + (" and downloading it failed (try `bash scripts/server.sh bybit-load`)"
                   if r["source"] == "bybit" else " (server.sh backfill)")
            )  # fmt: skip
        rows = rank(rows)
        text = summary(rid, r["source"], int(r["days"]), rows)
        await pool.execute(
            "UPDATE jarvis_backtests SET status = 'done', finished_at = now(), rows = $2::jsonb,"
            " summary = $3 WHERE id = $1",
            rid,
            jsonx.dumps(rows).decode(),
            text,
        )
        return text
    except Exception as e:
        log.exception("backtest %s failed", rid)
        await pool.execute(
            "UPDATE jarvis_backtests SET status = 'failed', finished_at = now(), error = $2"
            " WHERE id = $1",
            rid,
            str(e)[:500],
        )
        return f"failed: {e}"


async def latest(pool: Any, rid: int | None = None) -> dict[str, Any] | None:
    r = await pool.fetchrow(
        "SELECT * FROM jarvis_backtests WHERE id = $1" if rid else
        "SELECT * FROM jarvis_backtests ORDER BY id DESC LIMIT 1",
        *([rid] if rid else []),
    )  # fmt: skip
    if r is None:
        return None
    d = dict(r)
    d["rows"] = jsonx.loads(d["rows"]) if isinstance(d["rows"], str | bytes) else d["rows"]
    return d


async def _lab_row(pool: Any, name: str, symbol: str) -> dict[str, Any] | None:
    """A strategy's row for `symbol` in the newest finished lab run (None: not tested there; a
    "no data" row, no candles for the symbol in that run, is not a result)."""
    r = await pool.fetchrow(
        "SELECT id, finished_at, source, days, rows FROM jarvis_backtests WHERE status ="
        " 'done' ORDER BY id DESC LIMIT 1"
    )
    if r is None:
        return None
    rows = jsonx.loads(r["rows"]) if isinstance(r["rows"], str | bytes) else r["rows"]
    row = next((x for x in rows or [] if x["strategy"] == name and x["symbol"] == symbol), None)
    if row is None or not row.get("trades"):
        return None
    return {"run": r["id"], "finished_at": r["finished_at"], "source": r["source"],
            "days": r["days"], "verdict": row["verdict"], "trades": row["trades"],
            "avg_r": row["avg_r"], "win_rate": row["win_rate"], "pf": row["pf"]}  # fmt: skip


async def _paper_row(pool: Any, strategy: str, symbol: str) -> dict[str, Any]:
    """A paper strategy's live record on `symbol`."""
    p = await pool.fetchrow(
        "SELECT count(*) FILTER (WHERE closed_at IS NOT NULL) AS closed,"
        " count(*) FILTER (WHERE closed_at IS NULL) AS open,"
        " avg(coalesce(r_mult, pnl_usd / NULLIF(risk_usd, 0))) FILTER (WHERE closed_at IS NOT"
        " NULL) AS avg_r, count(*) FILTER (WHERE pnl_usd > 0) AS wins"
        " FROM bot_trades WHERE strategy = $1 AND symbol = $2 AND mode = 'paper'"
        " AND result IS DISTINCT FROM 'refused'",
        strategy, symbol,
    )  # fmt: skip
    return {"strategy": strategy, "closed": int(p["closed"]), "open": int(p["open"]),
            "wins": int(p["wins"]),
            "avg_r": round(float(p["avg_r"]), 3) if p["avg_r"] is not None else None}  # fmt: skip


async def smc_record(pool: Any, symbol: str, minutes: int) -> dict[str, Any]:
    """How smart money signals on `minutes` candles have done: the newest finished lab run's row
    (tested on 15m, 1h, 4h) and the live paper trades (15m, 1h). For the chart card and Jarvis."""
    from engine.strategies.registry import SMC_STRATEGIES

    name = f"smc_{minutes}m"
    strat = SMC_STRATEGIES.get(minutes)
    return {
        "minutes": minutes,
        "tested": name in SMC,
        "lab": await _lab_row(pool, name, symbol) if name in SMC else None,
        "paper": await _paper_row(pool, strat, symbol) if strat else None,
    }


async def club_record(pool: Any, symbol: str) -> dict[str, Any]:
    """The clubbed strategy's record on `symbol`: its lab row and its paper trades."""
    return {"lab": await _lab_row(pool, CLUB_STRATEGY, symbol),
            "paper": await _paper_row(pool, CLUB_STRATEGY, symbol)}  # fmt: skip


def club_record_text(rec: dict[str, Any]) -> str:
    lab, p = rec.get("lab"), rec["paper"]
    head = (
        f"Backtest (run #{lab['run']}): {lab['verdict']}, {(lab['avg_r'] or 0):+.2f}R per trade"
        f" over {lab['trades']} trades after fees."
        if lab
        else "Backtest: not in a lab run yet (backtest everything to test it)."
    )
    if p["closed"]:
        return head + f" Paper: {p['closed']} closed, {(p['avg_r'] or 0):+.2f}R per trade."
    return head + " Paper: no closed trades yet."


def record_text(rec: dict[str, Any]) -> str:
    """One sentence on a smart money record (Jarvis reads it before suggesting a signal)."""
    m = rec["minutes"]
    lab = rec.get("lab")
    if lab:
        head = (
            f"Backtest (run #{lab['run']}): {m}m signals {lab['verdict']},"
            f" {(lab['avg_r'] or 0):+.2f}R per trade over {lab['trades']} trades after fees."
        )
    elif rec.get("tested"):
        head = f"Backtest: {m}m signals not in a lab run yet (backtest everything to test them)."
    else:
        head = f"Backtest: the lab tests 15m, 1h and 4h smart money signals, not {m}m."
    p = rec.get("paper")
    if p and p["closed"]:
        head += f" Paper: {p['closed']} closed, {(p['avg_r'] or 0):+.2f}R per trade."
    elif p:
        head += " Paper: no closed trades yet."
    return head


async def main(argv: list[str]) -> int:
    from engine.common.config import get_settings
    from engine.common.db import connect_pool
    from engine.common.logging import setup_logging

    setup_logging()
    pool = await connect_pool(get_settings().postgres_dsn, max_size=2)
    try:
        print(await run(pool, int(argv[0])))
    finally:
        await pool.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))

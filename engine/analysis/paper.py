"""Bot / paper-trading analysis: how each strategy is really doing, and against its backtest.

Built only from closed `bot_trades` (paper or live; refused and never-filled trades are counted
apart). R = pnl_usd / risk_usd per trade (fees are already in pnl_usd). Read-only.

Per strategy: trades, win rate, net, average R, profit factor, expectancy, worst losing run,
max drawdown in R, the last 10 trades' average R (is it fading?), the cumulative R curve, and
the latest finished backtest of that strategy with a plain verdict. Splits (long / short,
symbol, entry kind, IST hour) show where it wins and loses.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

IST = timedelta(hours=5, minutes=30)
EXITS = {"tp": "take-profit", "sl": "stop-loss", "trail": "trailing stop"}
MIN_TRADES = 20  # fewer than this: too early to judge
# IST time-of-day buckets (crypto sessions for an Indian trader)
HOURS = (
    (0, 6, "00-06 night"),
    (6, 12, "06-12 Asia"),
    (12, 18, "12-18 Europe"),
    (18, 24, "18-24 US"),
)


def _r(t: dict[str, Any]) -> float | None:
    pnl, risk = t.get("pnl_usd"), t.get("risk_usd")
    if pnl is None or not risk:
        return None
    return float(Decimal(pnl) / Decimal(risk))


def _done(t: dict[str, Any]) -> bool:
    return t.get("result") not in ("refused", "cancelled") and _r(t) is not None


def ist_bucket(ts: datetime) -> str:
    h = (ts.astimezone(UTC) + IST).hour
    return next(name for lo, hi, name in HOURS if lo <= h < hi)


def stats(trades: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Headline numbers of closed trades (already filtered to done ones)."""
    ts = sorted(trades, key=lambda t: t["closed_at"])
    rs = [_r(t) or 0.0 for t in ts]
    pnls = [float(t["pnl_usd"]) for t in ts]
    n = len(ts)
    wins = [p for p in pnls if p > 0]
    loss = -sum(p for p in pnls if p < 0)
    run = worst_run = 0
    cum = peak = max_dd = 0.0
    for r in rs:
        run = run + 1 if r < 0 else 0
        worst_run = max(worst_run, run)
        cum += r
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)
    last = rs[-10:]
    hold = sum(
        (t["closed_at"] - (t.get("filled_at") or t["opened_at"])).total_seconds() for t in ts
    )
    return {
        "trades": n,
        "wins": len(wins),
        "win_rate": round(len(wins) / n * 100, 1) if n else None,
        "net_usd": round(sum(pnls), 2),
        "fees_usd": round(sum(float(t.get("fees_usd") or 0) for t in ts), 2),
        "avg_r": round(sum(rs) / n, 3) if n else None,
        "total_r": round(sum(rs), 2),
        "profit_factor": round(sum(wins) / loss, 2) if loss else None,
        "expectancy_usd": round(sum(pnls) / n, 2) if n else None,
        "best_r": round(max(rs), 2) if rs else None,
        "worst_r": round(min(rs), 2) if rs else None,
        "worst_losing_run": worst_run,
        "max_dd_r": round(max_dd, 2),
        "last10_avg_r": round(sum(last) / len(last), 3) if last else None,
        "avg_hold_min": round(hold / n / 60, 1) if n else None,
    }


def verdict(s: dict[str, Any], bt: dict[str, Any] | None) -> tuple[str, str]:
    """(level, text): level is ok / warn / bad / wait. Plain words for the owner."""
    n, avg = s["trades"], s["avg_r"]
    if n < MIN_TRADES:
        return "wait", f"Too early: {n} of {MIN_TRADES} trades needed to judge."
    if avg is None or avg <= 0:
        return "bad", f"Losing after {n} trades ({avg:+.2f}R per trade): keep it off live."
    if bt and bt.get("avg_r") is not None:
        gap = avg - float(bt["avg_r"])
        if gap >= -0.25:
            return "ok", (
                f"On track: {avg:+.2f}R vs backtest {float(bt['avg_r']):+.2f}R per trade."
                " Candidate for live_small."
            )
        return "warn", (
            f"Profitable but behind its backtest ({avg:+.2f}R vs {float(bt['avg_r']):+.2f}R):"
            " keep paper trading."
        )
    fading = s["last10_avg_r"] is not None and s["last10_avg_r"] < 0
    if fading:
        return "warn", f"Profitable overall ({avg:+.2f}R) but the last 10 trades lose: watch it."
    return "ok", f"Profitable: {avg:+.2f}R per trade over {n} trades (no backtest to compare)."


def analyse(
    rows: Iterable[dict[str, Any]],
    backtests: dict[str, dict[str, Any]] | None = None,
    strategy: str | None = None,
) -> dict[str, Any]:
    """rows: bot_trades rows (any state). backtests: strategy -> summary['all']."""
    backtests = backtests or {}
    all_rows = [dict(r) for r in rows if r.get("closed_at") is not None]
    done = [t for t in all_rows if _done(t)]
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for t in done:
        by[t["strategy"]].append(t)
    skipped: dict[str, dict[str, int]] = defaultdict(lambda: {"refused": 0, "cancelled": 0})
    for t in all_rows:
        if t.get("result") in ("refused", "cancelled"):
            skipped[t["strategy"]][t["result"]] += 1

    strategies = []
    for name in sorted(set(by) | set(skipped)):
        s = stats(by.get(name, []))
        bt = backtests.get(name)
        level, text = verdict(s, bt)
        cum = 0.0
        curve = []
        for t in sorted(by.get(name, []), key=lambda x: x["closed_at"]):
            cum += _r(t) or 0.0
            curve.append([t["closed_at"].isoformat(), round(cum, 2)])
        strategies.append({
            "strategy": name, **s, "refused": skipped[name]["refused"],
            "cancelled": skipped[name]["cancelled"], "curve": curve,
            "backtest": bt, "verdict": level, "verdict_text": text,
        })  # fmt: skip

    pick = [t for t in done if strategy is None or t["strategy"] == strategy]
    splits: dict[str, list[dict[str, Any]]] = {}
    keys: dict[str, Callable[[dict[str, Any]], str]] = {
        "side": lambda t: "long" if t["side"] == "buy" else "short",
        "symbol": lambda t: t["symbol"],
        "entry": lambda t: t.get("entry_kind") or "market",
        "hour_ist": lambda t: ist_bucket(t["opened_at"]),
        "exit": lambda t: EXITS.get(t["result"], "other"),
    }
    for split, key in keys.items():
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for t in pick:
            groups[key(t)].append(t)
        splits[split] = [
            {"key": k, **{f: stats(v)[f] for f in ("trades", "win_rate", "avg_r", "net_usd")}}
            for k, v in sorted(groups.items())
        ]
    return {
        "total": stats(done),
        "strategies": strategies,
        "splits": splits,
        "split_strategy": strategy,
    }


def _json(v: Any) -> dict[str, Any]:
    v = json.loads(v) if isinstance(v, str) else v
    return v if isinstance(v, dict) else {}


async def load(
    pool: Any, mode: str, days: int | None, strategy: str | None = None
) -> dict[str, Any]:
    since = datetime.now(UTC) - timedelta(days=days) if days else datetime(2000, 1, 1, tzinfo=UTC)
    rows = await pool.fetch(
        "SELECT strategy, mode, symbol, side, entry_kind, result, pnl_usd, fees_usd, risk_usd,"
        " opened_at, filled_at, closed_at FROM bot_trades_shown"
        " WHERE mode = $1 AND closed_at IS NOT NULL AND closed_at >= $2",
        mode,
        since,
    )
    bts: dict[str, dict[str, Any]] = {}
    for r in await pool.fetch(
        "SELECT DISTINCT ON (strategy) strategy, summary, request, finished_at FROM backtests"
        " WHERE status = 'done' AND summary IS NOT NULL ORDER BY strategy, finished_at DESC"
    ):
        summ = _json(r["summary"])
        part = summ.get("all")
        if part:
            req = _json(r["request"])
            bts[r["strategy"]] = {
                **part,
                "symbol": req.get("symbol"),
                "days": req.get("days"),
                "finished_at": r["finished_at"].isoformat() if r["finished_at"] else None,
            }
    out = analyse([dict(r) for r in rows], bts, strategy)
    return {"mode": mode, "days": days, **out}


def summary_lines(a: dict[str, Any]) -> list[str]:
    """Compact text for the AI analyst's snapshot."""
    period = f"last {a['days']} days" if a.get("days") else "all time"
    out = [f"Bot {a['mode']} results ({period}), R = pnl / planned risk, fees included:"]
    for s in a["strategies"]:
        bt = s.get("backtest")
        bt_txt = (
            f"; backtest {float(bt['avg_r']):+.2f}R/trade over {bt['trades']} trades"
            if bt and bt.get("avg_r") is not None
            else "; no backtest"
        )
        if s["trades"]:
            out.append(
                f"- {s['strategy']}: {s['trades']} trades, win {s['win_rate']}%, "
                f"{s['avg_r']:+.2f}R/trade (total {s['total_r']:+.2f}R, ${s['net_usd']:+,.2f}),"
                f" PF {s['profit_factor'] if s['profit_factor'] is not None else 'n/a'},"
                f" max DD {s['max_dd_r']}R, worst run {s['worst_losing_run']} losses,"
                f" last 10 {s['last10_avg_r']:+.2f}R/trade{bt_txt}."
                f" Verdict: {s['verdict_text']}"
            )
        else:
            out.append(f"- {s['strategy']}: no closed trades{bt_txt}.")
        if s["refused"] or s["cancelled"]:
            out.append(
                f"  ({s['refused']} refused by risk, {s['cancelled']} limit entries unfilled)"
            )
    for split in ("side", "hour_ist", "entry"):
        parts = [
            f"{g['key']} {g['trades']}tr {g['avg_r']:+.2f}R"
            for g in a["splits"].get(split, [])
            if g["avg_r"] is not None
        ]
        if parts:
            out.append(f"By {split.replace('_', ' ')}: " + ", ".join(parts))
    return out if a["strategies"] else [out[0], "- no closed bot trades yet."]


LEADER_PERIODS = ("today", "7d", "30d", "all")


def period_start(period: str, now: datetime) -> datetime:
    """'today' is the Indian day (from 00:00 IST); the rest count back from now."""
    if period == "today":
        ist = now.astimezone(UTC) + IST
        return ist.replace(hour=0, minute=0, second=0, microsecond=0) - IST
    days = {"7d": 7, "30d": 30}.get(period)
    return now - timedelta(days=days) if days else datetime(2000, 1, 1, tzinfo=UTC)


def rank(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Best first by R so far (closed + open), P&L breaking ties; ranks 1, 2, ..."""
    rows.sort(key=lambda x: (-(x["live_r"]), -(x["live_usd"])))
    for i, x in enumerate(rows, 1):
        x["rank"] = i
    return rows


async def leaderboard(
    pool: Any, mode: str, period: str, now: datetime | None = None
) -> dict[str, Any]:
    """Live table of the bot and the strategies: closed results in the period plus each open
    trade's unrealised result at the latest mark price, in R and USD, and which symbols it came
    from. Paper dollars are at each symbol's fixed size (bot_trades_shown, migration 0080)."""
    now = now or datetime.now(UTC)
    since = period_start(period, now)
    closed = [
        dict(r)
        for r in await pool.fetch(
            "SELECT strategy, symbol, result, pnl_usd, fees_usd, risk_usd, opened_at, filled_at,"
            " closed_at FROM bot_trades_shown WHERE mode = $1 AND closed_at >= $2"
            " AND result NOT IN ('refused', 'cancelled') AND pnl_usd IS NOT NULL",
            mode,
            since,
        )
    ]
    opens = await pool.fetch(
        "SELECT b.strategy, b.symbol, b.side, b.size, b.entry, b.stop_loss, b.risk_usd,"
        " b.filled_at, coalesce(p.contract_value, 1) AS cv,"
        " (SELECT price FROM mark_prices m WHERE m.symbol = b.symbol ORDER BY ts DESC LIMIT 1)"
        " AS mark FROM bot_trades_shown b LEFT JOIN products p ON p.symbol = b.symbol"
        " WHERE b.mode = $1 AND b.closed_at IS NULL",
        mode,
    )
    names = sorted({t["strategy"] for t in closed} | {o["strategy"] for o in opens})
    rows = []
    for name in names:
        s = stats([t for t in closed if t["strategy"] == name])
        open_r = open_usd = 0.0
        open_n = waiting = 0
        by: dict[str, dict[str, Any]] = {}

        def part(sym: str, by: dict[str, dict[str, Any]] = by) -> dict[str, Any]:
            return by.setdefault(sym, {"symbol": sym, "trades": 0, "r": 0.0, "usd": 0.0,
                                       "open": None, "waiting": False})  # fmt: skip

        for t in (t for t in closed if t["strategy"] == name):
            x = part(t["symbol"])
            x["trades"] += 1
            x["r"] += _r(t) or 0.0
            x["usd"] += float(t["pnl_usd"])
        for o in (o for o in opens if o["strategy"] == name):
            if o["filled_at"] is None:
                waiting += 1  # a limit entry not filled yet
                part(o["symbol"])["waiting"] = True
                continue
            open_n += 1
            x = part(o["symbol"])
            x["open"] = {"side": o["side"], "size": o["size"], "entry": float(o["entry"])}
            if o["mark"] is None:
                continue
            d = 1 if o["side"] == "buy" else -1
            usd = float((Decimal(o["mark"]) - Decimal(o["entry"])) * d * o["size"] * o["cv"])
            open_usd += usd
            r = usd / float(o["risk_usd"]) if o["risk_usd"] else 0.0
            open_r += r
            x["r"] += r
            x["usd"] += usd
        rows.append({
            "strategy": name, "trades": s["trades"], "wins": s["wins"],
            "win_rate": s["win_rate"], "avg_r": s["avg_r"], "total_r": s["total_r"],
            "net_usd": s["net_usd"], "open": open_n, "waiting": waiting,
            "open_r": round(open_r, 2), "open_usd": round(open_usd, 2),
            "live_r": round(s["total_r"] + open_r, 2),
            "live_usd": round(s["net_usd"] + open_usd, 2),
            "symbols": [x | {"r": round(x["r"], 2), "usd": round(x["usd"], 2)}
                        for x in sorted(by.values(), key=lambda x: -x["r"])],
        })  # fmt: skip
    return {"mode": mode, "period": period, "since": since.isoformat(), "rows": rank(rows)}

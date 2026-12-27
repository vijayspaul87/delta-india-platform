"""The weekly performance report (Mattermost, Sundays at ALERT_DAILY_SUMMARY_UTC, sent by the
Alert agent): equity change; your closed trades (round trips from fills, so manual, Delta
app, TradingView and strategy trades alike) with win rate, best / worst, average win / loss,
profit factor, per symbol and long vs short, against the previous week; the bot (paper and
live apart) with win rate, average R, per strategy and market vs limit entries; Risk
refusals and kill switch uses."""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import asyncpg

from engine.common.fx import inr, usd_inr
from engine.common.trading.pnl import closed_positions

D = Decimal
WEEK = timedelta(days=7)
LOOKBACK = timedelta(days=60)  # fills read to rebuild round trips that close this week


def trade_stats(pnls: Iterable[Decimal]) -> dict[str, Any]:
    """Count, wins, net, win rate, average win / loss and profit factor of closed trades."""
    xs = [D(p) for p in pnls]
    wins = [p for p in xs if p > 0]
    losses = [p for p in xs if p < 0]
    gross_loss = -sum(losses, D(0))
    return {
        "n": len(xs),
        "wins": len(wins),
        "net": sum(xs, D(0)),
        "win_rate": round(len(wins) / len(xs) * 100) if xs else None,
        "avg_win": sum(wins, D(0)) / len(wins) if wins else None,
        "avg_loss": -gross_loss / len(losses) if losses else None,
        "profit_factor": (sum(wins, D(0)) / gross_loss) if gross_loss else None,
    }


def money(v: Decimal | None) -> str:
    if v is None:
        return "—"
    return f"{'+' if v >= 0 else '-'}${abs(v):,.2f}"


async def _round_trips(pool: asyncpg.Pool, since: datetime, until: datetime) -> list[Any]:
    fills = [
        dict(r)
        for r in await pool.fetch(
            "SELECT symbol, side, size, price, ts FROM fills WHERE ts >= $1 AND ts < $2"
            " ORDER BY ts, fill_id",
            since - LOOKBACK,
            until,
        )
    ]
    cvs: dict[str, tuple[Decimal, bool]] = {}
    for p in await pool.fetch("SELECT symbol, contract_value, raw FROM products"):
        raw = json.loads(p["raw"]) if isinstance(p["raw"], str) else dict(p["raw"] or {})
        cvs[p["symbol"]] = (D(p["contract_value"] or 1), raw.get("notional_type") == "inverse")
    return [c for c in closed_positions(fills, cvs) if since <= c.closed_at < until]


async def build_weekly(
    pool: asyncpg.Pool, now: datetime, *, asset: str = "USD"
) -> tuple[str, str, dict[str, Any]]:
    since, prev = now - WEEK, now - 2 * WEEK
    eq_now = await pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = $1 ORDER BY ts DESC LIMIT 1", asset
    )
    eq_then = await pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = $1 AND ts <= $2 ORDER BY ts DESC"
        " LIMIT 1",
        asset,
        since,
    ) or await pool.fetchval(
        "SELECT equity FROM wallet_snapshots WHERE asset = $1 AND ts > $2 ORDER BY ts LIMIT 1",
        asset,
        since,
    )
    change = D(eq_now) - D(eq_then) if eq_now is not None and eq_then else None
    rate = await usd_inr(pool)

    def rupees(v: Decimal | None) -> str:  # " (≈ +₹5,845)" with a rate set
        return f" ({inr(v, rate, signed=True)})" if rate and v is not None else ""

    trips = await _round_trips(pool, since, now)
    last_week = await _round_trips(pool, prev, since)
    st = trade_stats(c.realized_pnl for c in trips)
    prev_net = sum((c.realized_pnl for c in last_week), D(0)) if last_week else None
    by_symbol: dict[str, Decimal] = {}
    by_side: dict[str, Decimal] = {}
    for c in trips:
        by_symbol[c.symbol] = by_symbol.get(c.symbol, D(0)) + c.realized_pnl
        side = "long" if c.direction > 0 else "short"
        by_side[side] = by_side.get(side, D(0)) + c.realized_pnl
    best = max(trips, key=lambda c: c.realized_pnl, default=None)
    worst = min(trips, key=lambda c: c.realized_pnl, default=None)

    bot: dict[str, Any] = {}
    for mode in ("paper", "live"):
        rows = await pool.fetch(
            "SELECT strategy, entry_kind, result, pnl_usd, risk_usd FROM bot_trades_shown"
            " WHERE mode = $1 AND closed_at >= $2 AND closed_at < $3 AND result <> 'refused'",
            mode,
            since,
            now,
        )
        done = [r for r in rows if r["result"] != "cancelled" and r["pnl_usd"] is not None]
        if not rows:
            continue
        s = trade_stats(r["pnl_usd"] for r in done)
        rs = [D(r["pnl_usd"]) / D(r["risk_usd"]) for r in done if r["risk_usd"]]
        per: dict[str, list[Decimal]] = {}
        for r in done:
            per.setdefault(r["strategy"], []).append(D(r["pnl_usd"]))
        kinds = {
            k: trade_stats(D(r["pnl_usd"]) for r in done if r["entry_kind"] == k)
            for k in ("market", "limit")
        }
        bot[mode] = s | {
            "avg_r": sum(rs, D(0)) / len(rs) if rs else None,
            "by_strategy": {k: trade_stats(v) for k, v in per.items()},
            "market": kinds["market"],
            "limit": kinds["limit"],
            "limit_unfilled": sum(1 for r in rows if r["result"] == "cancelled"),
        }

    refused = await pool.fetchval(
        "SELECT count(*) FROM order_intents WHERE status = 'rejected' AND created_at >= $1",
        since,
    )
    kills = await pool.fetchval(
        "SELECT count(*) FROM alert_log WHERE kind IN ('kill.manual', 'kill.auto') AND ts >= $1",
        since,
    )

    lines: list[str] = []
    if eq_now is not None:
        pct = f" ({change / D(eq_then) * 100:+.2f}%)" if change is not None and eq_then else ""
        lines.append(
            f"Equity {D(eq_now):,.2f} {asset}"
            + (f" ({inr(eq_now, rate)})" if rate else "")
            + (f", {money(change)}{pct}{rupees(change)} this week" if change is not None else "")
        )
    if st["n"]:
        lines.append(
            f"Your trades: {st['n']} closed, {st['wins']} won ({st['win_rate']}%),"
            f" net {money(st['net'])}{rupees(st['net'])}"
            + (f" (last week {money(prev_net)})" if prev_net is not None else "")
        )
        lines.append(
            f"Average win {money(st['avg_win'])} · average loss {money(st['avg_loss'])}"
            + (
                f" · profit factor {st['profit_factor']:.2f}"
                if st["profit_factor"] is not None
                else ""
            )
        )
        if best is not None and worst is not None:
            lines.append(
                f"Best {best.symbol} {money(best.realized_pnl)} · worst {worst.symbol}"
                f" {money(worst.realized_pnl)}"
            )
        lines.append(
            "Per symbol: " + ", ".join(f"{k} {money(v)}" for k, v in sorted(by_symbol.items()))
        )
        lines.append(
            "Long vs short: " + ", ".join(f"{k} {money(v)}" for k, v in sorted(by_side.items()))
        )
    else:
        lines.append("Your trades: none closed this week")
    for mode, b in bot.items():
        head = (
            f"Bot {mode.upper()}: {b['n']} trades, {b['wins']} won"
            + (f" ({b['win_rate']}%)" if b["win_rate"] is not None else "")
            + f", net {money(b['net'])}{rupees(b['net'])}"
            + (f", average {b['avg_r']:+.2f}R" if b["avg_r"] is not None else "")
        )
        lines.append(head)
        if len(b["by_strategy"]) > 1:
            lines.append(
                "  per strategy: "
                + ", ".join(
                    f"{k} {v['n']} / {money(v['net'])}" for k, v in sorted(b["by_strategy"].items())
                )
            )
        if b["limit"]["n"] or b["limit_unfilled"]:
            lines.append(
                f"  market entries {b['market']['n']} / {money(b['market']['net'])},"
                f" limit entries {b['limit']['n']} / {money(b['limit']['net'])}"
                f" ({b['limit_unfilled']} not filled)"
            )
    lines.append(f"Orders refused by Risk: {refused} · kill switch used: {kills}")

    title = "Weekly report" + (f": {money(st['net'])}" if st["n"] else "")
    payload = {
        "severity": "important",
        "equity": str(eq_now) if eq_now is not None else None,
        "change_7d": str(change) if change is not None else None,
        "net": str(st["net"]),
        "trades": st["n"],
        "win_rate": st["win_rate"],
        "prev_net": str(prev_net) if prev_net is not None else None,
        "bot": {m: {"n": b["n"], "net": str(b["net"])} for m, b in bot.items()},
        "usd_inr": str(rate) if rate else None,
    }
    return title, "\n".join(lines), payload

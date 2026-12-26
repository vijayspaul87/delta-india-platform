"""The record of a book from its R results (after fees), and whether it may be shown to the owner
as ready for live: Jarvis's own book and the backtest lab use the same rules."""

from __future__ import annotations

from typing import Any

READY = {"trades": 50, "avg_r": 0.10, "pf": 1.3, "max_dd_r": 10.0, "last": 20}


def stats(rs: list[float]) -> dict[str, Any]:
    """Record of a list of R results (after fees)."""
    n = len(rs)
    if not n:
        return {"trades": 0, "avg_r": None, "win_rate": None, "pf": None, "total_r": 0.0,
                "max_dd_r": 0.0}  # fmt: skip
    wins = [r for r in rs if r > 0]
    loss = -sum(r for r in rs if r < 0)
    eq = peak = dd = 0.0
    for r in rs:
        eq += r
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    return {
        "trades": n,
        "avg_r": round(sum(rs) / n, 3),
        "win_rate": round(len(wins) / n * 100, 1),
        "pf": round(sum(wins) / loss, 2) if loss > 0 else None,
        "total_r": round(sum(rs), 2),
        "max_dd_r": round(dd, 2),
    }


def halves(rs: list[float]) -> tuple[float, float]:
    """R per trade in the first and the second half of the record (in time order)."""
    if len(rs) < 2:
        return (rs[0] if rs else 0.0), 0.0
    m = len(rs) // 2
    return sum(rs[:m]) / m, sum(rs[m:]) / (len(rs) - m)


def readiness(rs: list[float]) -> dict[str, Any]:
    """Checks before the owner is told the book could go live (all must pass)."""
    s = stats(rs)
    h1, h2 = halves(rs)
    last = rs[-int(READY["last"]) :]
    checks = [
        ("trades", f"{s['trades']} closed trades (need {READY['trades']})",
         s["trades"] >= READY["trades"]),
        ("avg_r", f"R per trade after fees {s['avg_r'] or 0:+.2f} (need {READY['avg_r']:+.2f})",
         (s["avg_r"] or 0) >= READY["avg_r"]),
        ("pf", f"profit factor {s['pf'] or 0:.2f} (need {READY['pf']})",
         (s["pf"] or 0) >= READY["pf"]),
        ("halves", f"both halves positive ({h1:+.2f}R / {h2:+.2f}R)", h1 > 0 and h2 > 0),
        ("drawdown", f"max drawdown {s['max_dd_r']:.1f}R (max {READY['max_dd_r']:.0f}R)",
         s["max_dd_r"] <= READY["max_dd_r"] and s["trades"] > 0),
        ("recent", f"last {len(last)} trades {sum(last):+.1f}R (must be positive)",
         bool(last) and sum(last) > 0),
    ]  # fmt: skip
    return {
        "ready": all(ok for *_, ok in checks),
        "checks": [{"name": n, "text": t, "ok": ok} for n, t, ok in checks],
        **s,
    }

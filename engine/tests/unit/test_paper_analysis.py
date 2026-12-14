"""Bot / paper analysis: stats in R, verdicts against the backtest, splits, AI summary text."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from engine.analysis.paper import analyse, ist_bucket, stats, summary_lines, verdict

T0 = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)  # 08:30 IST


def trade(i: int, r: float, strategy: str = "ob_zones_7m", **kw: object) -> dict[str, object]:
    t = {
        "strategy": strategy, "mode": "paper", "symbol": "BTCUSD", "side": "buy",
        "entry_kind": "market", "result": "tp" if r > 0 else "sl",
        "pnl_usd": Decimal(str(r * 10)), "fees_usd": Decimal("0.5"), "risk_usd": Decimal(10),
        "opened_at": T0 + timedelta(hours=i), "filled_at": None,
        "closed_at": T0 + timedelta(hours=i, minutes=30),
    }  # fmt: skip
    t.update(kw)
    return t


def test_stats_in_r() -> None:
    s = stats([trade(0, 2), trade(1, -1), trade(2, -1), trade(3, 3)])
    assert (s["trades"], s["wins"], s["win_rate"]) == (4, 2, 50.0)
    assert s["avg_r"] == 0.75 and s["total_r"] == 3.0
    assert s["profit_factor"] == 2.5 and s["expectancy_usd"] == 7.5
    assert s["worst_losing_run"] == 2 and s["max_dd_r"] == 2.0
    assert s["avg_hold_min"] == 30.0 and s["fees_usd"] == 2.0


def test_verdicts() -> None:
    few = stats([trade(i, 1) for i in range(5)])
    assert verdict(few, None)[0] == "wait"
    losing = stats([trade(i, -1 if i % 2 else 0.5) for i in range(20)])
    assert verdict(losing, None)[0] == "bad"
    good = stats([trade(i, 2 if i % 2 else -1) for i in range(20)])  # +0.5R
    assert verdict(good, {"avg_r": 0.6, "trades": 45})[0] == "ok"
    assert verdict(good, {"avg_r": 1.2, "trades": 45})[0] == "warn"


def test_analyse_groups_splits_and_skips() -> None:
    rows = [
        trade(0, 2), trade(1, -1, side="sell"), trade(2, 1, strategy="trend_zones"),
        trade(3, 0, result="refused", pnl_usd=None), trade(4, 0, result="cancelled", pnl_usd=None),
        trade(5, 1, closed_at=None),
    ]  # fmt: skip
    a = analyse(rows, {"ob_zones_7m": {"avg_r": 0.82, "trades": 45}})
    by = {s["strategy"]: s for s in a["strategies"]}
    ob = by["ob_zones_7m"]
    assert (ob["trades"], ob["refused"], ob["cancelled"]) == (2, 1, 1)
    assert ob["curve"][-1][1] == 1.0 and ob["backtest"]["avg_r"] == 0.82
    assert a["total"]["trades"] == 3
    side = {g["key"]: g for g in a["splits"]["side"]}
    assert side["long"]["trades"] == 2 and side["short"]["avg_r"] == -1.0
    only = analyse(rows, strategy="trend_zones")
    assert [g["key"] for g in only["splits"]["side"]] == ["long"]
    assert ist_bucket(T0) == "06-12 Asia"


def test_summary_lines_for_the_ai() -> None:
    a = {"mode": "paper", "days": 30, **analyse([trade(i, 1) for i in range(3)])}
    text = "\n".join(summary_lines(a))
    assert "Bot paper results (last 30 days)" in text
    assert "ob_zones_7m: 3 trades, win 100.0%, +1.00R/trade" in text and "Too early" in text
    empty = {"mode": "live", "days": None, **analyse([])}
    assert summary_lines(empty)[-1] == "- no closed bot trades yet."

"""Autopilot rules (engine/autopilot): stop / target design, trade management, the review."""

from datetime import UTC, datetime

import pytest

from engine.agents.autopilot import pick_signal, session
from engine.autopilot.policy import (
    Live,
    against_trend,
    fees_r,
    lesson,
    manage_bar,
    plan_trade,
    round_away,
    simulate,
    size_for,
    trend_reaction,
)
from engine.autopilot.profiles import PROFILES, Exits, gold_closed
from engine.autopilot.review import VARIANTS, choose_exits, playbook, readiness, stats

BTC, GOLD = PROFILES["BTCUSD"], PROFILES["XAUTUSD"]


def test_stop_from_structure_widened_to_the_noise_floor_and_rounded() -> None:
    # structure 0.5 % below: kept (above the 0.25 % / 0.8 ATR floor), rounded to the 0.5 tick
    plan, why = plan_trade(BTC, BTC.exits, "buy", 100_000.0, 99_500.3, 200.0, 0.5)
    assert plan is not None and why == "stop from structure"
    assert plan["stop"] == 99_500.0 and plan["risk_pts"] == 500.0
    assert plan["tp"] == 101_500.0  # 3R
    assert (plan["unit"], plan["risk_units"], plan["tp_units"]) == ("points", 500.0, 1500.0)
    # the owner's scale: 1000 BTC points ($1000) next to 10000 gold pips ($100)
    assert BTC.units(1000) == 1000 and GOLD.units(100) == 10000
    # structure only 0.05 % away: widened to 0.25 % (the % floor beats 0.8 x ATR 50 = 40)
    plan, _ = plan_trade(BTC, BTC.exits, "buy", 100_000.0, 99_950.0, 50.0, 0.5)
    assert plan is not None and plan["stop"] == 99_750.0 and plan["stop_method"] == "% floor"
    # a wide ATR: the ATR floor wins
    plan, _ = plan_trade(BTC, BTC.exits, "sell", 100_000.0, 100_050.0, 500.0, 0.5)
    assert plan is not None and plan["stop"] == 100_400.0 and plan["stop_method"] == "ATR floor"
    assert plan["tp"] < 100_000.0


def test_no_trade_when_the_structure_needs_too_wide_a_stop_or_price_is_past_it() -> None:
    plan, why = plan_trade(BTC, BTC.exits, "buy", 100_000.0, 98_000.0, 200.0, 0.5)  # 2 %
    assert plan is None and "more than the 1.5% allowed" in why
    plan, why = plan_trade(BTC, BTC.exits, "buy", 100_000.0, 100_100.0, 200.0, 0.5)
    assert plan is None and "beyond the setup's stop" in why


def test_gold_has_its_own_band_and_target() -> None:
    # gold at 4,000: 0.5 % (20 points) is fine for gold, 1 % is too wide (max 0.8 %)
    plan, _ = plan_trade(GOLD, GOLD.exits, "buy", 4000.0, 3980.0, 5.0, 0.01)
    assert plan is not None and plan["stop"] == 3980.0 and plan["tp"] == 4050.0  # 2.5R
    # gold distances in pips ($0.01): 20 dollars = 2,000 pips; target 50 dollars = 5,000
    assert (plan["unit"], plan["risk_units"], plan["tp_units"]) == ("pips", 2000.0, 5000.0)
    assert plan_trade(GOLD, GOLD.exits, "buy", 4000.0, 3960.0, 5.0, 0.01)[0] is None
    # a tight gold structure is widened to 0.1 % (4 points), not BTC's 0.25 %
    plan, _ = plan_trade(GOLD, GOLD.exits, "buy", 4000.0, 3999.0, 1.0, 0.01)
    assert plan is not None and plan["stop"] == 3996.0


def test_size_follows_each_contract() -> None:
    # $5 risk: BTC 500 points x 0.001 BTC = $0.5 a contract -> 10; gold 20 x 0.001 -> 250
    assert size_for(5, 500, 0.001) == 10
    assert size_for(5, 20, 0.001) == 250
    assert size_for(5, 0, 0.001) == 0
    assert round_away(99.97, 0.5, "buy", stop=True) == 99.5
    assert round_away(100.2, 0.5, "sell", stop=True) == 100.5


def _live(exits: Exits | None = None) -> Live:
    return Live("buy", 100.0, 99.0, 99.0, 103.0, 0.5, 0, exits or Exits())


def test_break_even_then_trailing_then_trail_exit() -> None:
    t = _live()
    assert manage_bar(t, 0, 100.5, 99.5, 100.4) is None
    assert manage_bar(t, 60, 101.1, 100.2, 101.0) is None  # +1.1R: stop to entry
    assert t.stop == 100.0 and t.events[-1]["e"] == "be"
    assert manage_bar(t, 120, 102.0, 101.0, 101.9) is None  # +2R: trail 1.5 ATR behind
    assert t.stop == pytest.approx(101.25) and t.events[-1]["e"] == "trail"
    hit = manage_bar(t, 180, 101.5, 101.2, 101.3)
    assert hit == ("trail", 101.25)
    assert t.mfe_r == pytest.approx(2.0) and t.mae_r == pytest.approx(0.5)


def test_stop_first_target_time_and_break_even_exit() -> None:
    t = _live()
    assert manage_bar(t, 0, 103.5, 98.5, 100) == ("sl", 99.0)  # both touched: stopped
    t = _live()
    assert manage_bar(t, 0, 103.2, 99.8, 103.0) == ("tp", 103.0)
    t = _live(Exits(max_hold_min=2))
    assert manage_bar(t, 0, 100.2, 99.9, 100.1) is None
    assert manage_bar(t, 60, 100.2, 99.9, 100.1) == ("time", 100.1)
    t = _live()
    manage_bar(t, 0, 101.2, 100.1, 101.0)  # break-even
    assert manage_bar(t, 60, 100.5, 99.9, 100.0) == ("be", 100.0)


def test_simulate_and_fees() -> None:
    bars = [(i * 60, 100 + i * 0.2 + 0.1, 100 + i * 0.2 - 0.1, 100 + i * 0.2) for i in range(30)]
    res = simulate("buy", 100.0, 99.0, 0.5, Exits(tp_r=2, be_r=0, trail_after_r=0), bars, 0)
    assert res is not None and res[0] == "tp" and res[1] == pytest.approx(2.0)
    assert simulate("buy", 100.0, 99.0, 0.5, Exits(), bars[:3], 0) is None  # still open
    assert fees_r(100_000, 500, 0.0005) == pytest.approx(0.2)


def test_gold_market_hours() -> None:
    assert gold_closed(datetime(2026, 12, 19, 12, tzinfo=UTC))  # Saturday
    assert gold_closed(datetime(2026, 12, 18, 21, 30, tzinfo=UTC))  # Friday night
    assert gold_closed(datetime(2026, 12, 20, 21, tzinfo=UTC))  # Sunday before 22:00
    assert gold_closed(datetime(2026, 12, 20, 22, 5, tzinfo=UTC)) is None  # Sunday reopen
    assert "daily break" in (gold_closed(datetime(2026, 12, 16, 21, 10, tzinfo=UTC)) or "")
    assert gold_closed(datetime(2026, 12, 16, 10, tzinfo=UTC)) is None
    assert BTC.closed(datetime(2026, 12, 19, 12, tzinfo=UTC)) is None  # bitcoin never closes
    assert session(datetime(2026, 12, 16, 9, tzinfo=UTC)) == "London"


def test_pick_signal_takes_the_newest_fresh_setup_with_levels() -> None:
    now = 10_000.0
    sigs = [
        {"time": 9000, "close_time": 9420, "status": "idea"},
        {"time": 9100, "close_time": 9520, "status": "break"},  # no levels: never
        {"time": 8000, "close_time": 8420, "status": "retest"},  # stale
    ]
    assert pick_signal(sigs, now, 7)["time"] == 9000  # type: ignore[index]
    assert pick_signal(sigs[1:], now, 7) is None


def test_review_stats_playbook_and_readiness() -> None:
    s = stats([1.0, -1.0, 2.0, -0.5])
    assert s["trades"] == 4 and s["avg_r"] == 0.375 and s["pf"] == 2.0 and s["max_dd_r"] == 1.0
    pb = playbook({"idea": [1.0] * 25, "reversal": [-0.5] * 25, "frvp": [1.0] * 3})
    assert pb["idea"]["state"] == "on" and pb["reversal"]["state"] == "off"
    assert pb["frvp"]["state"] == "learning"
    good = readiness([1.0, -1.0, 1.5] * 20)
    assert good["ready"] and all(c["ok"] for c in good["checks"])
    young = readiness([1.0, -1.0, 1.5] * 5)
    assert not young["ready"] and not young["checks"][0]["ok"]


def test_exits_only_change_with_a_clear_gain_in_both_halves() -> None:
    cur = Exits(tp_r=3, be_r=1, trail_after_r=1.5)
    key = "tp3-be1-tr1.5"
    better = "tp2-be1-tr1.5"
    assert any(f"tp{v.tp_r:g}-be{v.be_r:g}-tr{v.trail_after_r:g}" == better for v in VARIANTS)
    few = {key: [0.1] * 10, better: [0.5] * 10}
    assert choose_exits(cur, few)[0] == cur  # too few trades
    many = {key: [0.1] * 40, better: [0.4] * 40}
    ex, why, table = choose_exits(cur, many)
    assert ex.tp_r == 2 and "better in both halves" in why and table[0]["key"] == better
    lucky = {key: [0.1] * 40, better: [1.5] * 20 + [-0.5] * 20}  # all in the first half
    assert choose_exits(cur, lucky)[0] == cur


def test_trend_reaction_cuts_losers_and_locks_winners() -> None:
    assert against_trend("buy", "down") and against_trend("sell", "up")
    assert not against_trend("buy", "up") and not against_trend("buy", None)
    t = _live()  # long from 100, stop 99 (1R = 1.0)
    assert trend_reaction(t, 99.5, "up") is None  # with the trend: nothing to do
    assert trend_reaction(t, 99.5, "down") == ("close", None)  # losing: cut it
    assert trend_reaction(t, 102.0, "down", 0.5) == ("protect", 101.0)  # +2R: lock +1R
    t.stop = 101.5
    assert trend_reaction(t, 102.0, "down", 0.5) is None  # the stop already protects more


def test_lesson_says_why_it_worked_or_failed() -> None:
    assert lesson("tp", 2.9, 3.1, 0.2, "Order block", "up", 3).startswith("Worked")
    assert "Failed fast" in lesson("sl", -1, 0.1, 1, "Order block", "up", 1)
    assert "then reversed" in lesson("sl", -1, 0.7, 1, "Retest", "down", 2)
    assert "break-even" in lesson("be", 0, 1.2, 0.3, "Retest", "down", 2)
    assert "trend turned" in lesson("invalidated", -0.4, 0.2, 0.5, "x", "up", 2)
    assert "12 h" in lesson("time", 0.1, 0.4, 0.3, "x", None, 12)

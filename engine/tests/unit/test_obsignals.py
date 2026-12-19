"""OB ideas: value-area levels, the Mattermost card."""

from engine.analysis.obsignals import value_area_levels
from engine.common.mmformat import alert_message
from engine.strategies.ta import Bar


def test_value_area_levels() -> None:
    bars = [Bar(i * 1800, 101, 102, 100, 101, 0) for i in range(144)]
    bars[5] = Bar(5 * 1800, 101, 110, 100, 109, 0)
    va = value_area_levels(bars)
    assert va is not None and va["val"] <= va["poc"] <= va["vah"] < 105
    assert value_area_levels(bars[:10]) is None


def test_signal_card() -> None:
    p = {"side": "sell", "entry": 45100, "stop": 45500, "target_2r": 44300, "target_4r": 43500,
         "trend": "down", "value_area": {"val": 44000, "vah": 46000, "poc": 45000},
         "note": "Manual idea"}  # fmt: skip
    att = alert_message("important", "signal.ob", "SELL idea BTCUSD", "", p)["attachments"][0]
    t = att["text"]
    assert "| :octagonal_sign: **Stop-loss** | 45,500.0 | +400 (1R) |" in t
    assert "| :moneybag: Target 2 | 43,500.0 | \u22121,600 (4R) |" in t
    assert "value area 44,000 to 46,000 (POC 45,000)" in t and att["color"] != ""


def test_zone_rejections_either_side_are_near_misses(monkeypatch) -> None:
    """A rejection from a zone the strategy didn't take (here: no signal at all) comes back as
    a near miss with the reasons, buy or sell, whatever the trend."""
    import engine.analysis.obsignals as mod
    from engine.strategies.bayes import OrderBlock
    from engine.strategies.mtf import Evaluation

    bars = [Bar(i * 60, 100, 101, 99, 100, 1) for i in range(60 * 24 * 2)]
    z = OrderBlock("bear", 102.0, 101.0, 0)

    def fake_eval(ltf, htf, p, zone):
        n = len(ltf)
        return Evaluation([-1] * n, [None] * n, [1.0] * n)

    def fake_touches(ltf, zone, p, minutes):
        return [(len(ltf) - 1, 1, 98.0, OrderBlock("bull", 99.5, 99.0, 0), 1.0),
                (len(ltf) - 2, -1, 102.5, z, 1.0)]  # fmt: skip

    monkeypatch.setattr(mod, "evaluate", fake_eval)
    monkeypatch.setattr(mod, "zone_touches", fake_touches)
    res = mod.signals_from(bars, 7, 1)
    sell, buy = res["signals"]
    assert sell["status"] == buy["status"] == "filtered"
    assert buy["side"] == "buy" and "against the 4h trend" in buy["why"]
    assert sell["side"] == "sell" and "against" not in sell["why"]
    assert buy["zone"] == {"top": 99.5, "btm": 99.0, "since": 0}


def test_zone_touches_finds_rejection(monkeypatch) -> None:
    """The detector: a wick into a supply zone and a close back below it, once per zone; a
    close inside the zone or a wick far past it is no rejection."""
    from types import SimpleNamespace

    import engine.analysis.obsignals as mod
    from engine.strategies.bayes import OrderBlock
    from engine.strategies.registry import OB_ZONES_7M_DEFAULTS

    z = OrderBlock("bear", 105.0, 104.0, 0)
    zone = [Bar(i * 1800, 100, 100.5, 99.5, 100, 1) for i in range(40)]  # ATR about 1
    monkeypatch.setattr(
        mod, "compute_bayes", lambda bars, s: SimpleNamespace(demand=[None] * 40, supply=[z] * 40)
    )
    t0 = 30 * 1800  # entries after 15 zone bars (ATR warmed up)
    ltf = [
        Bar(t0, 103.0, 104.5, 102.8, 104.2, 1),  # closes inside the zone: no
        Bar(t0 + 420, 103.0, 107.0, 102.8, 103.0, 1),  # wick 2 past the top: no
        Bar(t0 + 840, 103.5, 104.6, 103.0, 103.2, 1),  # into it, closed below: yes
        Bar(t0 + 1260, 103.5, 104.6, 103.0, 103.2, 1),  # the same zone again: no
    ]
    [(i, side, stop, hit, _av)] = mod.zone_touches(ltf, zone, OB_ZONES_7M_DEFAULTS, 7)
    assert (i, side, hit) == (2, -1, z) and stop > z.top


def test_near_miss_card_tells_the_story() -> None:
    p = {"side": "sell", "entry": 45920.0, "stop": 46100.0, "target_2r": 45560.0,
         "target_4r": 45200.0, "trend": "down",
         "zone": {"top": 45950.0, "btm": 45800.0, "since": 1797240600},
         "why": "entry outside the 3-day value area",
         "value_area_then": {"val": 46246.0, "vah": 47900.0, "poc": 47780.0},
         "note": "Enter at your own risk: not a strategy signal"}  # fmt: skip
    att = alert_message("info", "signal.near", "SELL? near miss", "", p)["attachments"][0]
    t = att["text"]
    assert "30m **supply order block at 45,800.0 to 45,950.0** (formed 14 Dec" in t
    assert "**rejected at 45,920.0**" in t
    assert "Skipped by the strategy:** entry outside the 3-day value area" in t
    assert ":mag: **Source:** 30m OB zones; the OB zones strategy skipped it" in t
    assert "(value area then 46,246.0 to 47,900.0)" in t and "**Enter at your own risk.**" in t
    assert att["color"] == "#f59e0b"


def test_reversal_up_after_lower_highs_and_lows() -> None:
    """A 30m downtrend (two lower highs, two lower lows), then a close above the last lower
    high: one reversal up, entry the close, stop the low since that high; once per swing."""
    from engine.analysis.obsignals import reversals

    # zig-zag down: highs 110, 106; lows 100, 96; then a rally closing at 108 (> 106)
    path = [101, 102, 103, 105, 107, 110, 107, 104, 101, 100, 102, 104, 106, 103, 99, 96,
            98, 100, 103, 105, 108, 109, 110, 109, 111]  # fmt: skip
    z = [Bar(i * 1800, p, p + 0.2, p - 0.2, p, 1) for i, p in enumerate(path)]
    [r] = reversals(z, 0)
    assert r["side"] == "buy" and r["status"] == "reversal"
    assert r["entry"] == 108 and r["level"] == 106.2  # the last lower high
    assert r["stop"] == 95.8 and r["target_2r"] == round(108 + 2 * (108 - 95.8), 1)
    assert "closed above the last lower high" in r["why"]
    assert reversals(z, z[-1].time + 1) == []  # older than `since`: not returned


def test_reversal_card() -> None:
    p = {"side": "buy", "entry": 45900.0, "stop": 45300.0, "target_2r": 47100.0,
         "target_4r": 48300.0, "trend": "down",
         "why": "30m downtrend broken: closed above the last lower high 45,800.0",
         "note": "Enter at your own risk: a possible trend reversal"}  # fmt: skip
    att = alert_message("info", "signal.reversal", "Trend reversal UP?", "", p)["attachments"][0]
    t = att["text"]
    assert "**Possible trend reversal**: 30m downtrend broken" in t
    assert "Against the 4h trend (down)" in t and "| :dart: **Entry** (limit) | **45,900.0** |" in t
    assert att["color"] == "#2563eb"


def _b(i: int, o: float, h: float, lo: float, c: float) -> Bar:
    return Bar(i * 420, o, h, lo, c, 1)


def test_retest_of_a_supply_zone_near_miss_is_a_probable_sell() -> None:
    """After a near-miss sell from a supply zone: price moves away below it, comes back into
    it and a red candle closes back below: one probable SELL, stop above the whole zone (not
    just the retest high inside it), plus the ATR buffer when one is given."""
    from engine.analysis.obsignals import retests

    parent = {"time": 0, "close_time": 420, "side": "sell", "status": "filtered",
              "zone": {"top": 101.0, "btm": 100.0, "since": 0}, "trend": "down"}  # fmt: skip
    ltf = [
        _b(1, 99.5, 99.8, 98.5, 98.8),  # away: high below the zone
        _b(2, 98.8, 100.4, 98.7, 100.2),  # back into it (closes inside: not yet)
        _b(3, 100.2, 100.6, 99.0, 99.2),  # red, closed back below: the retest held
        _b(4, 99.2, 100.5, 99.0, 99.6),  # (a second one is not sent)
    ]
    [r] = retests(ltf, [parent], 7)
    assert r["status"] == "retest" and r["side"] == "sell" and r["entry"] == 99.2
    assert r["stop"] == round(101.0 * 1.001, 1) and r["after"] == "near miss"  # beyond the zone
    assert "retest of the supply zone 100.0 to 101.0 held: closed back below" in r["why"]
    [rb] = retests(ltf, [parent], 7, lambda t: 0.5)  # + 0.2 x ATR, given by the caller
    assert rb["stop"] == round(101.0 * 1.001 + 0.5, 1)
    # a close above the zone first: the zone failed, no retest
    broken = [ltf[0], _b(2, 99.0, 101.5, 98.9, 101.4), ltf[2]]
    assert retests(broken, [parent], 7) == []
    # straight back without moving away first: no retest
    assert retests(ltf[1:], [parent], 7) == []


def test_retest_of_a_reversal_level_is_a_probable_buy() -> None:
    from engine.analysis.obsignals import retests

    parent = {"time": 0, "close_time": 420, "side": "buy", "status": "reversal",
              "level": 100.0, "zone": None, "trend": "down"}  # fmt: skip
    ltf = [
        _b(1, 100.5, 101.5, 100.4, 101.2),  # away above the broken high
        _b(2, 101.2, 101.3, 99.95, 100.0),  # back to it
        _b(3, 100.0, 100.9, 99.9, 100.8),  # green, closed above: held
    ]
    [r] = retests(ltf, [parent], 7)
    assert r["side"] == "buy" and r["entry"] == 100.8 and r["after"] == "trend reversal"
    assert r["stop"] == round(99.9 * (1 - 0.001), 1)  # just under the retest low
    assert "broken lower high 100.0 held: closed back above" in r["why"]


def test_retest_card() -> None:
    p = {"side": "sell", "entry": 45700.0, "stop": 45950.0, "target_2r": 45200.0,
         "target_4r": 44700.0, "trend": "down", "after": "near miss",
         "why": "retest of the supply zone 45,800.0 to 45,950.0 held: closed back below it",
         "note": "Retest confirmed"}  # fmt: skip
    att = alert_message("important", "signal.retest", "PROBABLE SELL", "", p)["attachments"][0]
    t = att["text"]
    assert ":rotating_light: **Probable SELL**: the near miss was retested and held" in t
    assert "With the 4h trend" in t and att["color"] not in ("", "#f59e0b")


def test_zone_break_flips_the_zone_and_its_retest_is_a_probable_trade(monkeypatch) -> None:
    """A candle closing above a supply zone: one break (now demand); price moves away up,
    comes back into the zone and a green candle closes back above: a probable BUY."""
    from types import SimpleNamespace

    import engine.analysis.obsignals as mod
    from engine.analysis.obsignals import retests, zone_breaks
    from engine.strategies.bayes import OrderBlock
    from engine.strategies.registry import OB_ZONES_7M_DEFAULTS

    z = OrderBlock("bear", 101.0, 100.0, 0)
    zone = [Bar(i * 1800, 99, 99.5, 98.5, 99, 1) for i in range(40)]
    monkeypatch.setattr(
        mod, "compute_bayes", lambda bars, s: SimpleNamespace(demand=[None] * 40, supply=[z] * 40)
    )
    t0 = 30 * 1800
    ltf = [
        Bar(t0, 100.2, 100.8, 100.1, 100.6, 1),  # inside the zone
        Bar(t0 + 420, 100.6, 101.6, 100.5, 101.5, 1),  # closes above it: broken
        Bar(t0 + 840, 101.5, 102.5, 101.4, 102.3, 1),  # away above
        Bar(t0 + 1260, 102.3, 102.4, 100.8, 101.0, 1),  # back into it
        Bar(t0 + 1680, 101.0, 101.9, 100.9, 101.8, 1),  # green, closed back above: held
    ]
    [(i, kind, hit)] = zone_breaks(ltf, zone, OB_ZONES_7M_DEFAULTS, 7)
    assert (i, kind, hit) == (1, "supply", z)
    brk = {"time": ltf[1].time, "close_time": ltf[1].time + 420, "side": "buy",
           "status": "break", "zone_kind": "supply", "trend": "down",
           "zone": {"top": 101.0, "btm": 100.0, "since": 0},
           "guide": mod.guide_row("down", "supply", "break")}  # fmt: skip
    [r] = retests(ltf, [brk], 7)
    assert r["status"] == "retest" and r["side"] == "buy" and r["after"] == "zone break"
    assert "retest of the broken supply zone 100.0 to 101.0 held" in r["why"]
    assert r["guide"]["do"].startswith("no sell; wait: a retest from above that holds")


def test_a_reversal_that_gives_way_is_a_false_break() -> None:
    """After a reversal up, price closes back below the broken high: a false break, SELL
    with the old down trend, stop above the level."""
    from engine.analysis.obsignals import retests

    rev = {"time": 0, "close_time": 420, "side": "buy", "status": "reversal", "level": 100.0,
           "stop": 98.0, "zone": None, "trend": "down"}  # fmt: skip
    ltf = [
        Bar(420, 100.5, 101.0, 100.3, 100.8, 1),
        Bar(840, 100.8, 100.9, 99.5, 99.6, 1),  # closes back below 100 - 0.1 %: failed
    ]
    [f] = retests(ltf, [rev], 7)
    assert f["status"] == "failed" and f["side"] == "sell" and f["entry"] == 99.6
    assert f["stop"] == 100.2  # 0.2 % beyond the level that gave way
    assert "a false break, the down trend goes on" in f["why"]
    assert f["guide"] == {"table": "reversal", "trend": "down", "move": "failed",
                          "means": "closed back below the broken high: a false break",
                          "do": "the down trend goes on: SELL"}  # fmt: skip


def test_guide_rows_and_the_card_line() -> None:
    from engine.analysis.obsignals import guide_row

    assert guide_row("down", "supply", "reject")["do"] == "SELL (the best trade)"
    assert guide_row("up", "supply", "break")["do"] == "BUY on a retest from above that holds"
    assert guide_row("none", "supply", "reject") is None  # no clear trend: no row
    p = {"side": "buy", "entry": 46500.0, "stop": 46000.0, "trend": "down",
         "zone_kind": "supply", "why": "a 7m candle closed above the supply zone",
         "guide": guide_row("down", "supply", "break"), "note": "wait"}  # fmt: skip
    att = alert_message("info", "signal.zone", "Zone broken", "", p)["attachments"][0]
    t = att["text"]
    assert ":construction: **Zone broken**: a 7m candle closed above the supply zone." in t
    assert "**Entry**" not in t  # nothing to trade yet
    assert ":ledger: **Guide** (zones): :arrow_down: down trend · supply · closed through" in t
    assert "**no sell; wait: a retest from above that holds -> BUY? (reversal, own risk)**" in t

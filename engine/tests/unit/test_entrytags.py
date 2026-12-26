"""Entry tags: trend, zone, room and stop, from bars closed before the entry only."""

from decimal import Decimal as D

from engine.agents.setups.bot import bad_levels, far_target, no_target
from engine.analysis import entrytags as T
from engine.strategies.bayes import OrderBlock
from engine.strategies.ta import Bar


def bars(n, minutes, px, step=0.0):
    return [Bar(i * minutes * 60, px + i * step, px + i * step + 5, px + i * step - 5,
                px + i * step, 1.0) for i in range(n)]  # fmt: skip


def context(step):
    c = T.EntryContext(bars(2400, 30, 1000, step / 8), bars(1200, 60, 1000, step / 4),
                       bars(300, 240, 1000, step))  # fmt: skip
    return c, 300 * 14400


def test_counter_trend_and_tight_stop():
    c, t = context(1.0)  # rising: EMA 50 above EMA 200; ATR(1h) = 10
    up = c.tags(t, "buy", 1300, 1280)
    assert up["counter_4h"] is False and up["tight_stop"] is False
    assert c.tags(t, "sell", 1300, 1305) == {**c.tags(t, "sell", 1300, 1305),
                                             "counter_4h": True, "tight_stop": True}  # fmt: skip


def test_zone_distance_and_room():
    c, t = context(0.0)
    c.supply = [OrderBlock("bear", 1050, 1040, 0)] * len(c.z30)
    c.demand = [OrderBlock("bull", 990, 980, 0)] * len(c.z30)
    far = c.tags(t, "sell", 1000, 1020)  # 40 below supply, ATR 10; demand 10 away, risk 20
    assert far["far_zone"] and far["no_room"]
    near = c.tags(t, "sell", 1035, 1055)
    assert not near["far_zone"] and not near["no_room"]
    c.supply = [None] * len(c.z30)
    assert c.tags(t, "sell", 1035, 1055)["far_zone"]  # no supply at all


def test_no_look_ahead():
    c, _t = context(1.0)
    assert "counter_4h" not in c.tags(100 * 14400, "buy", 1100, 1080)  # EMA 200 not known yet
    early = c.tags(250 * 14400, "buy", 1250, 1230)
    c2, _ = context(1.0)
    cut = T.EntryContext([b for b in c2.z30 if b.time + 1800 <= 250 * 14400],
                         [b for b in c2.h1 if b.time + 3600 <= 250 * 14400],
                         [b for b in c2.h4 if b.time + 14400 <= 250 * 14400])  # fmt: skip
    assert cut.tags(250 * 14400, "buy", 1250, 1230) == early


def test_groups_and_verdicts():
    rows = [({"counter_4h": True}, -0.5)] * 20 + [({"counter_4h": False}, 0.2)] * 20
    g = T.groups(rows)[0]
    assert g["n"] == 20 and g["avg_r"] == -0.5 and T.verdict(g) == "worse"
    assert T.verdict(T.groups(rows[1:])[0]) == "few"
    ok = [({"counter_4h": True}, -0.1)] * 20 + [({"counter_4h": False}, 0.0)] * 20
    assert T.verdict(T.groups(ok)[0]) == "same"


def test_target_equal_to_the_entry_is_never_a_trade():
    assert "target" in bad_levels("sell", D(100), D(105), D(100))
    assert "stop" in bad_levels("sell", D(100), D(100), D(90))
    assert bad_levels("sell", D(100), D(105), far_target("sell", D(100))) is None
    assert bad_levels("buy", D(100), D(95), far_target("buy", D(100))) is None
    assert no_target(100, far_target("sell", D(100))) and not no_target(100, 110)

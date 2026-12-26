"""The weekly tune-up's rules (engine/analysis/tuneup.py): a variant wins only with enough
trades, a real gain and a better result in both halves; the card's words; which alert kinds are
doubted and which are proposed for trust again (engine/analysis/verdict.py)."""

import math
import random

from engine.analysis import tuneup, verdict
from engine.strategies.mtf import MtfParams
from engine.strategies.registry import SCHEMAS
from engine.strategies.ta import Bar


def bars(days: int) -> list[Bar]:
    random.seed(7)
    out, p, t0 = [], 50_000.0, 1_700_000_000
    for i in range(days * 1440):
        o = p
        p *= math.exp(random.gauss(0, 0.0008) + 0.00002 * math.sin(i / 4000))
        out.append(Bar(t0 + 60 * i, o, max(o, p) * 1.0003, min(o, p) * 0.9997, p, 1.0))
    return out


def test_tune_tries_each_knob_and_only_a_clear_winner_wins() -> None:
    one = bars(120)
    p = MtfParams.from_params(SCHEMAS["ob_bands"][1])
    res = tuneup.tune(one, p, one[0].time + 40 * 86400)
    knobs = {r["knob"] for r in res["tried"]}
    assert knobs == {"trail_atr", "breakeven_r", "rr", "value_area_days", "strong_close"}
    assert all(r["to"] != r["from"] for r in res["tried"])
    for r in res["tried"]:  # "ok" means every rule held
        if r["ok"]:
            assert r["trades"] >= tuneup.MIN_TRADES and r["gain"] >= tuneup.MIN_GAIN
            assert r["first"] > res["base"]["first"] and r["second"] > res["base"]["second"]
    best = res["best"]
    oks = [r for r in res["tried"] if r["ok"]]
    assert best == (max(oks, key=lambda r: r["gain"]) if oks else None)


def test_the_card_words() -> None:
    res = {
        "base": {"all": {"avg_r": 0.2, "trades": 40, "max_dd_pct": 5.0}, "first": 0.1,
                 "second": 0.3},
        "best": {"knob": "trail_atr", "from": 10.0, "to": 8.0, "gain": 0.15, "trades": 42,
                 "avg_r": 0.35, "first": 0.2, "second": 0.5, "max_dd_pct": 4.5},
    }  # fmt: skip
    title, why = tuneup.explain("ob_bands", res, 180)
    assert title == "Tune OB bands (vj_bayes_ob): trailing stop (ATR) 10 -> 8"
    assert why.startswith("Last 180 days: +0.35R per trade vs +0.20R now (42 vs 40 trades)")
    assert "better in both halves (+0.20 / +0.50 vs +0.10 / +0.30)" in why


def test_alert_kinds_doubted_and_trusted_again() -> None:
    rows = [
        {"source": "signal.reversal", "kind": "follow", "graded": 25, "target": 5, "stop": 18},
        {"source": "signal.ob", "kind": "follow", "graded": 25, "target": 12, "stop": 10},
        {"source": "signal.near", "kind": "follow", "graded": 8, "target": 0, "stop": 8},
    ]
    ch = verdict.trust_changes(rows, {})
    # 5 of 25 (20 %) reached 2R: doubted; signal.ob works; signal.near has too few to judge
    assert [(c["source"], c["trusted"]) for c in ch] == [("signal.reversal", False)]
    assert ch[0]["why"] == "signal.reversal calls reached 2R only 5 of 25 times (20%) lately"
    # already doubted: not again; its ideas worked since: trust proposed
    ch = verdict.trust_changes(rows, {"signal.reversal": (12, 6)})
    assert [(c["source"], c["trusted"]) for c in ch] == [("signal.reversal", True)]
    assert verdict.trust_changes(rows, {"signal.reversal": (12, 3)}) == []
    # a doubted kind's call is WAIT, with the reason
    from engine.tests.unit.test_verdict import report

    v = verdict.make(report(1, 1, 1, 1), "buy", "signal.reversal calls rarely reach 2R")
    assert v and v["call"] == "WAIT" and v["why"] == "signal.reversal calls rarely reach 2R"

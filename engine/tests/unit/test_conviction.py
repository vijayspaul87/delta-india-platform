"""Conviction: the score for one side, the strong / medium grades, the market sentence."""

import asyncio

import pytest

from engine.analysis import conviction as C
from engine.analysis.tradereview import ReviewError
from engine.analysis.trend import Frame, Report


def rep(trends, price=100.0, support=99.5, resistance=101.0, funding=0.0, rsi=50.0, news=0):
    frames = [Frame(tf, price, price, price, rsi, 0.5, 0.0, t) for tf, t in trends.items()]
    return Report("BTCUSD", price, frames, 0, 0, "up", support, resistance, 1.0, "",
                  funding_pct=funding, news=[{}] * news)  # fmt: skip


ALL_UP = {"daily": 1, "4h": 1, "1h": 1, "15m": 1}


def test_full_agreement_is_strong():
    c = C.score(rep(ALL_UP, funding=0.0), "buy", claude="buy")
    assert c is not None and c.score == 7 and c.grade == "STRONG"
    # ATR(4h) is 0.5: the stop 1.5 of it away, then a trail 5 of it behind
    assert c.stop == 99.25 and c.atr == 0.5
    assert c.exits == {"stop0": "99.25", "atr": "0.5", "mult": 5.0, "after_r": 1.0, "be_r": 0}
    assert c.entry == 100.0


def test_exit_plan_in_words():
    c = C.score(rep(ALL_UP, price=50000.0, support=49990.0), "buy")
    said = C.exit_words(c, (375.0, 1000))
    # ATR 250: stop 375 away; the trail (1,250 behind) passes the first stop from +875
    assert "From 50,875.0 on, keep the stop 1,250 points below the highest price" in said
    assert "At 1,000 lots the stop costs about $375." in said and "no target" in said
    down = C.score(rep({"4h": -1, "1h": -1, "15m": -1}, price=50000.0), "sell")
    assert down.stop == 50375.0
    assert "From 49,125.0 on" in C.exit_words(down) and "above the lowest" in C.exit_words(down)


def test_no_4h_range_no_idea():
    r = rep(ALL_UP)
    for f in r.frames:
        f.atr_pct = float("nan")
    assert C.score(r, "buy") is None


def test_against_the_4h_trend_is_not_scored():
    assert C.score(rep({"4h": -1, "1h": 1, "15m": 1}), "buy") is None
    assert C.score(rep({"4h": 0, "1h": 1}), "buy") is None


def test_grades_by_score():
    # 4h agrees (+2), nothing else, funding not crowded (+1): 3 -> no grade
    c = C.score(rep({"4h": 1, "1h": -1, "15m": -1}, support=50.0, resistance=200.0), "buy")
    assert c is not None and c.score == 3 and c.grade == ""
    # + 1h (+1) + level (+1): 5 -> STRONG
    c = C.score(rep({"4h": 1, "1h": 1, "15m": -1}), "buy")
    assert c.score == 5 and c.grade == "STRONG"
    # 4h + 15m + level + funding: 5 with no 1h; a medium needs 4
    c = C.score(rep({"4h": 1, "1h": -1, "15m": 1}, support=50.0), "buy")
    assert c.score == 4 and c.grade == "MEDIUM"


def test_strong_needs_the_1h_too():
    # 4h + 15m + level + Claude + funding = 6, but the 1h is not there: a WAIT with the reason
    for side, d in (("buy", 1), ("sell", -1)):
        near = {"support": 99.5} if d > 0 else {"resistance": 100.5}
        mixed = C.score(rep({"4h": d, "1h": 0, "15m": d}, **near), side, claude=side)
        assert mixed.score == 6 and mixed.needs_1h and "no clear trend" in mixed.wait_1h
        against = C.score(rep({"4h": d, "1h": -d, "15m": d}, **near), side, claude=side)
        assert against.needs_1h and f"points {'down' if d > 0 else 'up'}" in against.wait_1h
        assert f"for the {side}" in C.card(against, "") and "STRONG" not in C.card(against, "")
        assert C.score(rep({"4h": d, "15m": d}, **near), side, claude=side).needs_1h  # not known
        agree = C.score(rep({"4h": d, "1h": d, "15m": d}, **near), side, claude=side)
        assert agree.grade == "STRONG" and not agree.needs_1h
    # a MEDIUM is only graded: no WAIT for it
    assert not C.score(rep({"4h": 1, "1h": -1, "15m": 1}, support=50.0), "buy").needs_1h


def test_crowded_funding_against_the_side_costs_a_point():
    # crowded longs paying: a buy loses the funding point (score 5 with the level point)
    up = C.score(rep({"4h": 1, "1h": 1, "15m": 1}, funding=0.05), "buy")
    assert up.score == 5 and not any("funding not crowded" in p for p in up.parts)
    # the same crowding helps a sell: no point lost
    down = C.score(rep({"4h": -1, "1h": -1, "15m": -1}, funding=0.05), "sell")
    assert down.score == 5  # no level point here (resistance 1 point away, outside 0.5 stop)


def test_sentiment_in_plain_words():
    s = C.sentiment(rep(ALL_UP, funding=0.05, rsi=75.0, news=2))
    assert s.startswith("Trends agree: up on most timeframes.")
    assert "longs are crowded and paying" in s and "1h RSI 75: overbought." in s
    assert "2 major headlines in 12 h." in s
    mixed = C.sentiment(rep({"4h": 1, "1h": -1, "15m": 1, "daily": -1}, rsi=25.0, news=1))
    assert "Trends mixed (2 up, 2 down)." in mixed and "oversold" in mixed
    assert "1 major headline in 12 h." in mixed


def test_card_lists_reasons_and_market():
    c = C.score(rep(ALL_UP), "buy", claude="buy")
    text = C.card(c, "Trends agree.")
    assert "STRONG BUY" in text and "score 7 of 7" in text and "Claude's signal agrees" in text
    assert "**Market:** Trends agree." in text
    assert "Claude's review" not in text  # MEDIUM: no review
    assert "**Claude's review:** send: fine." in C.card(c, "Trends agree.", "send: fine.")


def test_review_prompt_has_the_card_facts():
    c = C.score(rep(ALL_UP), "buy", claude="buy")
    p = C.review_prompt(c, "Trends agree.")
    assert "STRONG BUY BTCUSD, score 7 of 7" in p and "- 4h trend agrees (+2)" in p
    assert "entry 100.0, stop 99.2, then a trailing stop" in p and "Market: Trends agree." in p
    assert "Record of these alerts on BTCUSD: none yet" in p
    assert "BTCUSD: 3 right, 9 failed" in C.review_prompt(c, "x", "3 right, 9 failed")


def test_parse_review_takes_only_a_clear_answer():
    assert C.parse_review('{"verdict": "hold", "reason": "RSI is\\n stretched."}') == (
        "hold", "RSI is stretched.")  # fmt: skip
    for bad in ("", "hold", "[]", "null", '{"verdict": "hold"}', '{"verdict": "no", "reason": "x"}',
                '{"verdict": "hold", "reason": " "}'):  # fmt: skip
        with pytest.raises(ReviewError):
            C.parse_review(bad)


async def test_only_a_clear_hold_stops_an_alert(monkeypatch):
    c = C.score(rep(ALL_UP), "buy", claude="buy")

    async def says(verdict):
        return verdict, "Because."

    assert await C._review(lambda *_: says("hold"), c, "") == (False, "hold: Because.")
    assert await C._review(lambda *_: says("send"), c, "") == (True, "send: Because.")
    assert await C._review(None, c, "") == (True, "not reviewed by Claude (it is off)")

    async def broken(*_):
        raise ReviewError("rate limited")

    assert await C._review(broken, c, "") == (True, "not reviewed by Claude (rate limited)")

    async def slow(*_):
        await asyncio.sleep(5)

    monkeypatch.setattr(C, "REVIEW_S", 0.01)
    ok, why = await C._review(slow, c, "")
    assert ok and why.startswith("not reviewed by Claude (no answer in")

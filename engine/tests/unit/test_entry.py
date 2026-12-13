"""Entry setups (both directions, Risk-page SL/TP, fees) and signed button contexts."""

from engine.analysis.entry import build, htf_direction
from engine.analysis.trend import Frame, Report
from engine.common.mmactions import sign, verify
from engine.common.mmformat import setup_message
from engine.strategies.ta import Bar


def report(trend: int) -> Report:
    fr = [Frame(tf, 100, 99, 98, 50, 0.5, 1, trend) for tf in ("1h", "4h")]
    return Report(
        "BTCUSD", 100, fr, 5 * trend, 5, "up" if trend > 0 else "down", None, None, None, ""
    )


def m1(d: int, n: int = 300, pull: int = 0) -> list[Bar]:
    """A steady trend (d = +1 / -1); `pull` last bars move back against it."""
    out, p = [], 50_000.0
    for i in range(n):
        p *= 1 + d * 0.0003 * (-3 if i >= n - pull else 1)
        out.append(Bar(i * 60, p, p * 1.0004, p * 0.9996, p))
    return out


def test_no_trade_when_htf_disagrees() -> None:
    mixed = report(1)
    mixed.frames[1].trend = -1
    assert htf_direction(mixed) == 0
    s = build("BTCUSD", m1(1), mixed, stop_pct=0.5, rr=2)
    assert s.status == "no_trade" and "disagree" in s.reason and not s.tradable


def test_long_wait_uses_risk_page_sl_tp() -> None:
    s = build("BTCUSD", m1(1), report(1), stop_pct=0.5, rr=2, tick=0.5)
    assert s.side == "buy" and s.status == "wait" and s.entry < s.price
    assert abs((s.entry - s.stop_loss) / s.entry * 100 - 0.5) < 0.01
    assert abs((s.take_profit - s.entry) - 2 * (s.entry - s.stop_loss)) < 1
    assert s.entry % 0.5 == 0 and s.rr_after_fees < s.rr and s.tradable


def test_short_mirrors() -> None:
    s = build("ETHUSD", m1(-1), report(-1), stop_pct=0.5, rr=2)
    assert s.side == "sell" and s.tradable and s.stop_loss > s.entry > s.take_profit


def test_fees_make_tiny_stops_skip() -> None:
    s = build("BTCUSD", m1(1), report(1), stop_pct=0.02, rr=1, maker=0.0002, taker=0.0005)
    assert s.status == "skip" and "fees" in s.reason


def test_signed_context_and_card() -> None:
    key = b"k" * 32
    tok = sign(key, {"a": "place", "setup": {"id": "x"}}, 60)
    assert verify(key, tok)["setup"] == {"id": "x"}
    assert verify(b"other" * 8, tok) is None
    body, mac = tok.rsplit(".", 1)
    assert verify(key, body[:-2] + "AA." + mac) is None
    assert verify(key, sign(key, {"a": "x"}, -1)) is None  # expired
    s = build("BTCUSD", m1(1), report(1), stop_pct=0.5, rr=2).to_dict()
    att = setup_message(s, [{"name": "Place order"}], 25)["attachments"][0]
    assert "LONG BTCUSD" in att["title"] and att["actions"][0]["name"] == "Place order"
    assert any(f["value"] == "25 contracts" for f in att["fields"])


def test_points_preset_overrides_percent() -> None:
    s = build("BTCUSD", m1(1), report(1), stop_pct=0.5, rr=2, preset=(100.0, 300.0))
    assert round(s.entry - s.stop_loss) == 100 and round(s.take_profit - s.entry) == 300
    assert round(s.rr, 2) == 3.0


def test_strategy_settings_change_the_setup() -> None:
    from engine.analysis.entry import StrategyParams

    s = build(
        "ETHUSD", m1(-1), report(-1), stop_pct=0.5, rr=2, params=StrategyParams(direction="long")
    )
    assert s.status == "no_trade" and "shorts are switched off" in s.reason
    s = build(
        "BTCUSD",
        m1(1),
        report(1),
        stop_pct=0.5,
        rr=2,
        params=StrategyParams(entry_ema_3m=50, valid_min=30),
    )
    assert s.tradable and "EMA 50" in s.trigger and s.valid_until - s.created == 1800
    strict = build(
        "BTCUSD", m1(1), report(1), stop_pct=0.5, rr=2, params=StrategyParams(min_rr_after_fees=5)
    )
    assert strict.status == "skip"

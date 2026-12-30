"""The picture on a trade alert: what it draws, its signed link, and never in an alert's way."""

import struct

import pytest

from engine.common import alertchart as A
from engine.common.mmformat import alert_message
from engine.strategies.ta import Bar

KEY = b"k" * 32
SIG = {"symbol": "BTCUSD", "side": "buy", "entry": 48_852.5, "stop": 48_727.5,
       "target_2r": 49_102.5, "verdict": {"call": "BUY"}}  # fmt: skip
SETUP = {"symbol": "BTCUSD", "side": "sell", "status": "wait", "entry": 100.0,
         "stop_loss": 101.0, "take_profit": 98.0}  # fmt: skip


def bars(n: int) -> list[Bar]:
    return [Bar(i * 420, 48_800 + i, 48_830 + i, 48_780 + i, 48_810 + i) for i in range(n)]


class Bus:
    prefix = "t:"

    class redis:
        @staticmethod
        async def set(*_a, **_k):
            return None

        @staticmethod
        async def get(_k):
            return KEY


def test_what_is_drawn():
    d = A.spec("signal.ob", SIG, 1000)
    assert d == {"s": "BTCUSD", "m": 7, "t": 1000, "d": "BUY", "c": "BUY", "e": 48_852.5,
                 "x": 48_727.5, "a": 49_102.5}  # fmt: skip
    w = A.spec("setup", {"setup": SETUP}, 1000)
    assert w["c"] == "WAIT" and w["d"] == "SELL" and w["m"] == 3 and w["x"] == 101
    assert A.spec("signal.strong", {**SIG, "target_2r": 500_000}, 1)["a"] == 0  # no made-up target
    assert A.spec("setup", {"setup": {**SETUP, "status": "no_trade"}}) is None
    assert A.spec("kill.auto", SIG) is None and A.spec("signal.zone", {"symbol": "BTCUSD"}) is None


def test_only_our_own_links_open():
    d = A.spec("signal.ob", SIG, 1000)
    tok = A.token(KEY, d)
    assert A.read(KEY, tok) == d
    assert A.read(b"x" * 32, tok) is None and A.read(KEY, "x" + tok) is None
    assert A.read(KEY, "") is None and A.read(KEY, "a.é") is None


async def test_the_link_goes_through_mattermosts_proxy_and_never_stops_an_alert():
    url = await A.link(Bus, "http://api:8000", "https://chat.example/", "signal.ob", SIG)
    assert url.startswith("https://chat.example/api/v4/image?url=http%3A%2F%2Fapi%3A8000%2Fintegr")
    assert await A.link(Bus, "http://api:8000", "", "signal.ob", SIG) is None  # not set up
    assert await A.link(Bus, "http://api:8000", "https://c", "fill", {"entry": 1}) is None
    broken = type("B", (), {"prefix": "t:", "redis": None})
    assert await A.link(broken, "http://api:8000", "https://c", "signal.ob", SIG) is None
    top, rest = alert_message("important", "signal.ob", "t", "", SIG, url)["attachments"]
    assert top["image_url"] == url and "BUY BTC at 48,852.5" in top["title"]  # picture first
    assert rest["text"] and "title" not in rest and "image_url" not in rest
    assert (
        "image_url" not in alert_message("important", "signal.ob", "t", "", SIG)["attachments"][0]
    )


@pytest.mark.parametrize("n", [0, 1, 45, 120])
@pytest.mark.parametrize(
    "change",
    [{}, {"a": 0}, {"d": "SELL", "x": 48_900, "a": 0}, {"c": "WAIT"}, {"x": 48_852.4, "a": 48_853}],
)
def test_it_draws_with_any_levels_and_any_number_of_candles(n, change):
    png = A.draw({**A.spec("signal.ob", SIG, 1000), **change}, bars(n))
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == (A.W, A.H)


def test_labels_never_print_over_each_other():
    ys = A._spread([500, 505, 510], 116, 170, 780)
    assert ys[1] - ys[0] >= 116 and ys[2] - ys[1] >= 116
    low = A._spread([700, 760, 779], 116, 170, 780)
    assert low == [548, 664, 780]

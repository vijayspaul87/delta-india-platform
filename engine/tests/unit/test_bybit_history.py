"""Bybit history loader, without the network: trades become 1m candles whichever order the file
is in (both seen in Bybit's archive), days to load are picked from the archive listing, and the
check says CLOSE only when the moves agree past a steady price gap."""

import math
from datetime import date

from engine.scripts import bybit_history as bh


def row(ts, px, size=1.0):
    return [str(ts), "BTCUSDT", "Buy", str(size), str(px), "PlusTick", "id"]


TRADES = [row(60, 100), row(60, 101), row(70, 105), row(65, 99), row(119, 102), row(119, 103),
          row(120.5, 104, 2)]  # fmt: skip


def test_minutes_oldest_first_with_ties():
    bars = bh.minutes_from_trades(TRADES, 0.001)
    # equal timestamps: the earlier row opens, the later row closes
    assert bars == [(60, 100, 105, 99, 103, 6000.0), (120, 104, 104, 104, 104, 2000.0)]


def test_minutes_newest_first_with_ties():
    newest_first = sorted(TRADES, key=lambda r: float(r[0]), reverse=True)
    # within a tie the newest-first file lists the later trade first
    bars = bh.minutes_from_trades(newest_first, 0.001)
    assert bars[0][1] == 101 and bars[0][4] == 102  # open/close follow the file's order
    assert bars[0][2:4] == (105, 99) and bars[1] == (120, 104, 104, 104, 104, 2000.0)


def test_archive_listing_and_days_to_fetch():
    names = ["BTCUSDT2026-12-15", "BTCUSDT2026-12-17", "BTCUSDT2026-12-16", "ETHUSDT2026-12-16",
             "BTCUSDT2026-12-10", "BTCUSDT2026-12-18"]  # fmt: skip
    html = "".join(f'<a href="{n}.csv.gz">{n}</a>' for n in names)
    days = bh.archive_days(html, "BTCUSDT")
    assert days[0] == date(2026, 12, 10) and len(days) == 5
    stored = {date(2026, 12, 10): 1440, date(2026, 12, 16): 1440}
    today = date(2026, 12, 18)
    # stored old days skipped; the last two finished days always reloaded; never today
    assert bh.to_fetch(days, stored, None, today) == [
        date(2026, 12, 15), date(2026, 12, 16), date(2026, 12, 17)]  # fmt: skip
    assert bh.to_fetch(days, {}, date(2026, 12, 16), today) == [date(2026, 12, 16),
                                                               date(2026, 12, 17)]  # fmt: skip


def test_symbols_and_proxy_names():
    assert bh.proxy("BTCUSD") == "BYBIT:BTCUSD"
    assert bh.symbols("btcusd, XAUTUSD") == ["BTCUSD", "XAUTUSD"]
    try:
        bh.symbols("ETHUSD")
    except SystemExit as e:
        assert "ETHUSD" in str(e)
    else:
        raise AssertionError("unknown symbol accepted")


def test_check_close_past_a_steady_gap_and_different_otherwise():
    delta = {60 * i: 3600 + 20 * math.sin(i / 50) + 3 * math.sin(i / 7) for i in range(3000)}
    gold = {t: px * (1 - 0.0012) + (0.2 if t % 120 else -0.2) for t, px in delta.items()}
    r = bh.compare(gold, delta)
    assert r["common"] == 3000 and abs(r["gap_pct"] + 0.12) < 0.01
    assert r["resid_med_pct"] < 0.01 and r["corr15"] > 0.99
    assert bh.verdict(r).startswith("CLOSE")
    noise = {t: 3600 + 15 * math.sin(t / 60 / 13 + 1) for t in delta}  # unrelated moves
    assert bh.verdict(bh.compare(noise, delta)).startswith("DIFFERENT")
    assert bh.verdict(bh.compare({}, delta)).startswith("NO OVERLAP")

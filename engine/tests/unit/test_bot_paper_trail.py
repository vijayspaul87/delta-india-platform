"""Paper trades replay the strategy's exits: break-even, trailing stop, target."""

from decimal import Decimal as D

from engine.agents.setups.bot import paper_exit_trail

TRAIL = {"stop0": 2970, "atr": 10, "mult": 2, "after_r": 1, "be_r": 0}  # R = 30


def bars(*hl: tuple[float, float]) -> list[tuple[D, D]]:
    return [(D(str(h)), D(str(lo))) for h, lo in hl]


def test_trailing_stop_follows_the_best_price_and_exits() -> None:
    # up to 3040 (+40 = 1.33R): trail 3040 - 20 = 3020; then a dip to 3015 hits it
    res, px, stop = paper_exit_trail("buy", D(3000), D(9000), TRAIL,
                                     bars((3010, 2995), (3040, 3005), (3030, 3015)))  # fmt: skip
    assert (res, px, stop) == ("trail", D(3020), D(3020))


def test_open_trade_reports_its_current_stop() -> None:
    res, px, stop = paper_exit_trail("buy", D(3000), D(9000), TRAIL, bars((3025, 3001)))
    assert res is None and px is None and stop == D(2970)  # under 1R: not trailing yet
    res, _, stop = paper_exit_trail("buy", D(3000), D(9000), TRAIL, bars((3050, 3001)))
    assert res is None and stop == D(3030)


def test_original_stop_and_short_side_and_breakeven() -> None:
    assert paper_exit_trail("buy", D(3000), D(9000), TRAIL, bars((3005, 2960)))[:2] == (
        "sl", D(2970))  # fmt: skip
    short = {**TRAIL, "stop0": 3030}
    res, px, _ = paper_exit_trail("sell", D(3000), D(0), short,
                                  bars((2995, 2950), (2985, 2960)))  # fmt: skip
    assert (res, px) == ("trail", D(2970))  # best 2950 + 20
    be = {**TRAIL, "mult": 0, "be_r": 1}
    res, px, _ = paper_exit_trail("buy", D(3000), D(9000), be, bars((3031, 3001), (3010, 2999)))
    assert (res, px) == ("trail", D(3000))  # stop moved to entry after 1R
    assert paper_exit_trail("buy", D(3000), D(3060), TRAIL, bars((3061, 3001)))[:2] == (
        "tp", D(3060))  # fmt: skip

"""Bot maths: size from $ risk, paper exits (stop first), PnL with fees."""

from decimal import Decimal as D

from engine.agents.setups.bot import bot_size, paper_exit, trade_pnl


def test_size_from_risk() -> None:
    assert bot_size(D(5), D(300), D("0.001"), 50) == 16  # BTC: 5 / (300 x 0.001)
    assert bot_size(D(5), D(10), D("0.01"), 500) == 50  # ETH: 5 / (10 x 0.01)
    assert bot_size(D(25), D(300), D("0.001"), 50) == 50  # capped by max order size
    assert bot_size(D(5), D(0), D("0.001"), 50) == 0


def test_paper_exit() -> None:
    sl, tp = D(99), D(102)
    assert paper_exit("buy", sl, tp, [(D("100.5"), D("99.5")), (D("102.1"), D(100))]) == ("tp", tp)
    assert paper_exit("buy", sl, tp, [(D("102.5"), D("98.9"))]) == ("sl", sl)  # both: stop
    assert paper_exit("sell", D(101), D(98), [(D(100), D("97.9"))]) == ("tp", D(98))
    assert paper_exit("buy", sl, tp, [(D(101), D(100))]) is None


def test_pnl_with_fees() -> None:
    pnl, fees = trade_pnl(
        "buy", D(100_000), D(100_300), 16, D("0.001"), D("0.0002"), D("0.0005"), "tp"
    )
    assert fees == D("1.1210")  # 0.016 BTC: 0.80 taker in + 0.32 maker out
    assert pnl == D("4.8000") - fees
    pnl, _ = trade_pnl("sell", D(3_500), D(3_510), 50, D("0.01"), D(0), D(0), "sl")
    assert pnl == D("-5.0000")


def test_paper_fill_and_which_waits_get_a_limit() -> None:
    from engine.agents.setups.bot import is_limit_wait, paper_fill
    from engine.analysis.entry import Setup

    bars = [(D(101), D("100.5")), (D("100.4"), D("99.9")), (D(99), D(98))]
    assert paper_fill("buy", D(100), bars) == 1
    assert paper_fill("sell", D(101), bars) == 0
    assert paper_fill("buy", D(90), bars) is None

    def s(status: str, side: str, entry: float, price: float) -> Setup:
        return Setup("BTCUSD", status, side, entry, 0, 0, price=price)

    assert is_limit_wait(s("wait", "buy", 100, 101))  # long, price above: pullback limit
    assert is_limit_wait(s("wait", "sell", 100, 99))  # short, price below
    assert not is_limit_wait(s("wait", "buy", 100, 100))  # in the zone: becomes READY
    assert not is_limit_wait(s("wait", "buy", 100, 99))
    assert not is_limit_wait(s("ready", "buy", 100, 101))

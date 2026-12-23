from engine.analysis import challenge as C


def test_app_r_skips_open_and_wait_calls():
    calls = [{"outcome": "target"}, {"outcome": "stop"}, {"outcome": None}, {"outcome": "time"}]
    assert C.app_r(calls) == [2.0, -1.0, 0.0]


def test_own_trades_need_a_planned_stop():
    trades = [
        {"id": 1, "risk": 30, "pnl_gross": 60},
        {"id": 2, "risk": None, "pnl_gross": 10},
        {"id": 3, "risk": 20, "pnl_gross": None},
    ]
    scored, unscored = C.own_r(trades)
    assert scored == [2.0] and unscored == [2, 3]


def test_too_early_until_both_sides_have_enough_trades():
    calls = [{"outcome": "target"}] * 12
    trades = [{"id": i, "risk": 10, "pnl_gross": -10} for i in range(3)]
    board = C.scoreboard(calls, trades)
    assert board["leader"] == "too early"
    assert board["app"].total_r == 24.0 and board["app"].trades == 12


def test_leader_by_average_r_before_fees():
    calls = [{"outcome": "target"}] * 6 + [{"outcome": "stop"}] * 4  # avg 0.8R
    trades = [{"id": i, "risk": 10, "pnl_gross": 5} for i in range(10)]  # avg 0.5R
    assert C.scoreboard(calls, trades)["leader"] == "app"

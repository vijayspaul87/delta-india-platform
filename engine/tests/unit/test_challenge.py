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


def _call(i, side, outcome, minutes=0, sym="BTCUSD"):
    from datetime import UTC, datetime, timedelta

    t = datetime(2027, 1, 5, 9, 0, tzinfo=UTC) + timedelta(minutes=minutes)
    return {"id": i, "symbol": sym, "idea_side": side, "outcome": outcome, "created_at": t}


def _trade(r, direction=1, minutes=10, sym="BTCUSD"):
    from datetime import UTC, datetime, timedelta

    t = datetime(2027, 1, 5, 9, 0, tzinfo=UTC) + timedelta(minutes=minutes)
    return {"symbol": sym, "direction": direction, "opened_at": t, "r": r}


def test_pair_matches_the_app_call_on_the_same_side_and_symbol():
    calls = [_call(1, "buy", "target"), _call(2, "sell", "stop")]
    p = C.pair(_trade(0.5), calls)
    assert p == {"symbol": "BTCUSD", "side": "buy", "you": 0.5, "app": 2.0, "winner": "app",
                 "call_id": 1}  # fmt: skip


def test_pair_calls_the_winner_and_ignores_far_or_other_side_calls():
    assert C.pair(_trade(3.0), [_call(1, "buy", "target")])["winner"] == "you"
    assert C.pair(_trade(2.0), [_call(1, "buy", "target")])["winner"] == "tie"
    assert C.pair(_trade(1.0), [_call(1, "buy", "target", minutes=200)]) is None  # too far
    assert C.pair(_trade(1.0, direction=-1), [_call(1, "buy", "target")]) is None  # other side
    assert C.pair(_trade(None), [_call(1, "buy", "target")]) is None  # no planned stop

"""What the app would have done with a trade run by hand (engine/common/trading/whatif.py)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from engine.common.trading.limits import RiskLimits
from engine.common.trading.whatif import replay, what_if, what_if_text
from engine.jarvis import tools as T
from engine.strategies.ta import Bar


def bars(*hl):
    return [Bar(60 * i, h, h, lo, lo, 0.0) for i, (h, lo) in enumerate(hl)]


def test_replay_stop_target_trail_and_part():
    lim = RiskLimits()  # break-even at +1R, trail from +1.5R, part 50 % at +1R
    none = lambda t: None  # noqa: E731  (no ATR: only the break-even step can move the stop)
    # long 100, stop 90 (1R = 10), target 120
    down = bars((101, 99), (100, 89))
    got = replay(True, D(100), D(90), D(120), down, none, lim, trail=False, partial=False)
    assert got["exit"] == 90 and got["why"] == "stop-loss" and got["at"] == 60
    # up to +1.1R, then all the way back: plain stop loses 1R, the trailed one is out at
    # break-even (entry + fees), and part profit banked half at +1R
    back = bars((111, 100), (105, 89))
    plain = replay(True, D(100), D(90), D(120), back, none, lim, trail=False, partial=False)
    assert plain["exit"] == 90
    tr = replay(True, D(100), D(90), D(120), back, none, lim, trail=True, partial=True)
    assert tr["why"] == "break-even stop" and tr["exit"] == D("100.1") and tr["part"] == 110
    # the target; and a short mirrors it
    assert replay(True, D(100), D(90), D(120), bars((121, 100)), none, lim, trail=True,
                  partial=False)["why"] == "take-profit"  # fmt: skip
    sh = replay(False, D(100), D(110), D(80), bars((101, 79)), none, lim, trail=False,
                partial=False)  # fmt: skip
    assert sh["exit"] == 80 and sh["why"] == "take-profit"
    # nothing hit: still open at the last close
    assert replay(True, D(100), D(90), D(120), bars((101, 99)), none, lim, trail=False,
                  partial=False)["why"] == "still open"  # fmt: skip


async def test_what_if_on_a_trade_placed_on_delta(pg_pool, bus):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    t0 = now - timedelta(minutes=120)
    await pg_pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, '{}')"
    )
    # flat at 50000, a spike to 50700 twenty minutes in, then a slide to 49400
    rows = []
    for i in range(-300, 121):
        px = 50000.0
        hi = lo = px
        if i == 20:
            hi = 50700.0
        if i >= 40:
            px = hi = lo = 49400.0
        rows.append(("BTCUSD", t0 + timedelta(minutes=i), px, hi, lo, px))
    await pg_pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ($1,'1m',false,$2,$3,$4,$5,$6,'t')",
        rows,
    )
    # bought 10 lots by hand on Delta at 50000, sold 100 minutes later at 49400
    await pg_pool.executemany(
        "INSERT INTO fills (fill_id, order_id, client_order_id, origin, side, size, price, role,"
        " ts, symbol) VALUES ($1,$2,NULL,'external',$3,10,$4::numeric,'taker',$5,'BTCUSD')",
        [("f1", 1, "buy", "50000", t0), ("f2", 2, "sell", "49400", t0 + timedelta(minutes=100))],
    )
    (r,) = await what_if(pg_pool, 3)
    assert r["origin"] == "external" and r["pnl"] == D("-6.000")  # 10 x 0.001 x -600
    # Risk page defaults: 0.5 % stop (250 points), 1:2 target (50500): the spike hits it
    assert r["stop"] == 49750 and r["target"] == 50500
    assert r["spike"]["range"] == 700 and r["best"] == 50700
    a = r["plans"]["A"]
    assert a["why"] == "take-profit" and a["pnl"] == D("5.000") and a["better_by"] == D("11.000")
    text = what_if_text([r])
    assert "on Delta itself" in text and "take-profit" in text and "better than you did" in text
    # Jarvis reads the same
    _, said, ok = await T.run_tool(T.Ctx(pg_pool, bus, 0), "what_if_app", {"trades": 1})
    assert ok and "$11.00 better than you did" in said
    assert "No closed trades" in what_if_text(await what_if(pg_pool, 3, "XAUTUSD"))

from decimal import Decimal

import pytest

from engine.common.products import Product
from engine.common.trading.limits import RiskLimits
from engine.common.trading.models import Action, OrderIntent, Side
from engine.common.trading.risk import (
    MarkView,
    OpenOrderView,
    PositionView,
    RiskContext,
    evaluate,
)

BTC = Product.model_validate(
    {"id": 84, "symbol": "BTCUSD", "tick_size": "0.1", "contract_value": "0.001",
     "notional_type": "vanilla", "state": "live"}
)  # fmt: skip
ETH = Product.model_validate(
    {"id": 85, "symbol": "ETHUSD", "tick_size": "0.01", "contract_value": "0.01",
     "notional_type": "vanilla", "state": "live"}
)  # fmt: skip
# 1 BTC contract at 50k = $50 notional; 1 ETH contract at 3k = $30.


def ctx(**kw) -> RiskContext:
    base = dict(
        kill_active=False,
        products={"BTCUSD": BTC, "ETHUSD": ETH},
        marks={"BTCUSD": MarkView(Decimal(50000), 1.0), "ETHUSD": MarkView(Decimal(3000), 1.0)},
        positions={},
        open_orders=[],
        equity_now=Decimal(1000),
        equity_day_start=Decimal(1000),
        orders_last_minute=0,
        limits=RiskLimits(),
    )
    base.update(kw)
    return RiskContext(**base)


def buy(size=1, price="50000", symbol="BTCUSD", **kw) -> OrderIntent:
    params = {"side": "buy", "size": size, **kw}
    if params.get("kind", "limit") in ("limit", "stop_limit", "take_profit_limit"):
        params.setdefault("limit_price", price)
    return OrderIntent.create("manual", Action.PLACE, symbol, **params)


def sell(size=1, **kw) -> OrderIntent:
    return OrderIntent.create("manual", Action.PLACE, "BTCUSD", side="sell", size=size, **kw)


def failed(d) -> set[str]:
    return {c.name for c in d.checks if not c.ok}


def test_small_order_approved():
    d = evaluate(buy(), ctx())
    assert d.approved, d.reason
    assert d.reason is None


def test_old_account_data_blocks_new_risk_only():
    fresh, old = ctx(account_age_s=30.0), ctx(account_age_s=400.0)
    assert evaluate(buy(), fresh).approved
    d = evaluate(buy(), old)
    assert not d.approved and "account_data_fresh" in failed(d)
    # getting out is never blocked by old numbers
    held = ctx(account_age_s=400.0, positions={"BTCUSD": PositionView("BTCUSD", 2)})
    assert evaluate(sell(size=2, kind="market", reduce_only=True), held).approved
    assert evaluate(OrderIntent.create("manual", Action.CANCEL_ALL, "BTCUSD"), old).approved


def test_max_order_size():
    d = evaluate(buy(10), ctx(limits=RiskLimits(max_order_size=5)))
    assert not d.approved and "max_order_size" in failed(d)
    assert "10 > 5" in (d.reason or "")


def test_max_order_notional():
    d = evaluate(buy(101), ctx())  # 101 * 50 = 5050 > 5000
    assert failed(d) == {"max_order_notional"}


def test_position_limit_counts_open_orders():
    lim = RiskLimits(max_position_notional=Decimal(1000))
    c = ctx(
        limits=lim,
        positions={"BTCUSD": PositionView("BTCUSD", 10)},  # $500
        open_orders=[OpenOrderView(1, "BTCUSD", Side.BUY, 8, Decimal(49000))],  # +$400
    )
    assert evaluate(buy(2), c).approved  # 20 contracts = $1000
    assert "max_position_notional" in failed(evaluate(buy(3), c))
    # selling reduces exposure, so a sell of the same size is fine
    assert evaluate(sell(3, limit_price="50000"), c).approved


def test_total_exposure_and_correlation_group():
    lim = RiskLimits(
        max_total_exposure=Decimal(900),
        correlation_groups={"majors": {"symbols": ["BTCUSD", "ETHUSD"], "max_notional": 800}},
    )
    c = ctx(limits=lim, positions={"ETHUSD": PositionView("ETHUSD", 20)})  # $600
    assert evaluate(buy(4), c).approved  # +$200 = 800
    assert failed(evaluate(buy(5), c)) == {"correlation_group.majors"}  # 850
    assert failed(evaluate(buy(7), c)) == {"correlation_group.majors", "max_total_exposure"}


def test_fat_finger_band():
    assert "price_band.limit_price" in failed(evaluate(buy(price="56000"), ctx()))
    assert evaluate(buy(price="52000"), ctx()).approved


def test_mark_missing_or_stale_fails_closed():
    assert "mark_price" in failed(evaluate(buy(), ctx(marks={})))
    stale = {"BTCUSD": MarkView(Decimal(50000), 120.0)}
    assert "mark_price" in failed(evaluate(buy(), ctx(marks=stale)))


def test_daily_loss_and_unknown_equity():
    c = ctx(equity_day_start=Decimal(1000), equity_now=Decimal(499))
    assert failed(evaluate(buy(), c)) == {"daily_loss"}
    assert failed(evaluate(buy(), ctx(equity_now=None))) == {"daily_loss"}


def test_rate_and_open_order_limits():
    assert failed(evaluate(buy(), ctx(orders_last_minute=30))) == {"order_rate"}
    many = [OpenOrderView(i, "BTCUSD", Side.SELL, 1, Decimal(51000), reduce_only=True)
            for i in range(50)]  # fmt: skip
    assert "max_open_orders" in failed(evaluate(buy(), ctx(open_orders=many)))


def test_liquidation_distance_blocks_adding():
    pos = {"BTCUSD": PositionView("BTCUSD", 5, liquidation_price=Decimal(48500))}  # 3%
    assert "liquidation_distance" in failed(evaluate(buy(), ctx(positions=pos)))


def test_kill_switch_blocks_new_risk_but_allows_reducing():
    pos = {"BTCUSD": PositionView("BTCUSD", 5)}
    c = ctx(kill_active=True, positions=pos)
    assert failed(evaluate(buy(), c)) == {"kill_switch"}
    assert evaluate(sell(5, kind="market", reduce_only=True), c).approved
    for action in (Action.CANCEL_ALL, Action.CLOSE_ALL):
        assert evaluate(OrderIntent.create("manual", action), c).approved
    lev = OrderIntent.create("manual", Action.SET_LEVERAGE, "BTCUSD", leverage=5)
    assert not evaluate(lev, c).approved


def test_reduce_only_skips_exposure_and_loss_checks():
    pos = {"BTCUSD": PositionView("BTCUSD", 200)}  # $10k, above some limits
    c = ctx(positions=pos, equity_now=Decimal(0), marks={"BTCUSD": MarkView(Decimal(50000), 999)})
    assert evaluate(sell(200, kind="market", reduce_only=True), c).approved
    assert evaluate(
        sell(200, kind="market", reduce_only=True), ctx(positions=pos, marks={})
    ).approved
    # but a reduce-only that would flip the position is treated as new risk
    assert "mark_price" in failed(evaluate(sell(201, kind="market", reduce_only=True), c))
    # reduce-only on the wrong side is rejected
    assert "reduce_only_reduces" in failed(evaluate(buy(1, reduce_only=True), ctx(positions=pos)))


def test_modify_checked_as_resized_order():
    o = OpenOrderView(7, "BTCUSD", Side.BUY, 2, Decimal(50000))
    c = ctx(open_orders=[o], limits=RiskLimits(max_order_size=5))
    ok = OrderIntent.create("manual", Action.MODIFY, "BTCUSD", order_id=7, size=5)
    bad = OrderIntent.create("manual", Action.MODIFY, "BTCUSD", order_id=7, size=6)
    far = OrderIntent.create("manual", Action.MODIFY, "BTCUSD", order_id=7, limit_price=60000)
    missing = OrderIntent.create("manual", Action.MODIFY, "BTCUSD", order_id=8, size=1)
    assert evaluate(ok, c).approved
    assert failed(evaluate(bad, c)) == {"max_order_size"}
    assert failed(evaluate(far, c)) == {"price_band.limit_price"}
    assert failed(evaluate(missing, c)) == {"order_exists"}


@pytest.mark.parametrize(("lev", "ok"), [(5, True), (10, True), (25, False)])
def test_set_leverage(lev, ok):
    i = OrderIntent.create("manual", Action.SET_LEVERAGE, "BTCUSD", leverage=lev)
    assert evaluate(i, ctx()).approved is ok


def test_unknown_or_halted_product():
    assert failed(evaluate(buy(symbol="NOPE"), ctx())) == {"product_known"}
    halted = Product.model_validate({**BTC.model_dump(), "state": "halted"})
    assert "product_live" in failed(evaluate(buy(), ctx(products={"BTCUSD": halted})))


# ------------------------------------------------------------------ live: stop-loss required


def test_stop_loss_required_when_enabled():
    live = ctx(limits=RiskLimits(require_stop_loss=True))
    d = evaluate(buy(), live)
    assert "stop_loss_required" in failed(d)
    assert "add a bracket stop-loss" in d.reason
    assert evaluate(buy(bracket_stop_loss_price="49500"), live).approved
    wrong = evaluate(buy(bracket_stop_loss_price="50500"), live)
    assert "stop_loss_required" in failed(wrong) and "below 50000" in wrong.reason
    short = OrderIntent.create("manual", Action.PLACE, "BTCUSD", side="sell", size=1,
                               limit_price="50000", bracket_stop_loss_price="50500")  # fmt: skip
    assert evaluate(short, live).approved
    # off by default (testnet)
    assert evaluate(buy(), ctx()).approved


def test_stop_rule_exempts_closes_and_strategy_runner():
    live = ctx(
        limits=RiskLimits(require_stop_loss=True),
        positions={"BTCUSD": PositionView("BTCUSD", 2)},
    )
    assert evaluate(sell(size=2, kind="market", reduce_only=True), live).approved
    runner = OrderIntent.create("strategy:ob_bands", Action.PLACE, "BTCUSD", side="buy",
                                size=1, limit_price="50000")  # fmt: skip
    assert evaluate(runner, live).approved


def test_equity_based_notional_limits_replace_the_fixed_ones():
    """M x equity: order cap M x equity, position 1.2 M, exposure and groups 1.5 M; the fixed
    dollar limits no longer apply. Equity 1,000 and M = 2 -> order 2,000 (40 BTC contracts)."""
    lim = RiskLimits(
        max_order_notional=Decimal(100),  # would refuse everything if still used
        max_position_notional=Decimal(100),
        max_total_exposure=Decimal(100),
        correlation_groups={"majors": {"symbols": ["BTCUSD", "ETHUSD"], "max_notional": 100}},
        equity_notional_multiple=Decimal(2),
    )
    assert evaluate(buy(40), ctx(limits=lim)).approved  # $2,000 = 2 x equity
    d = evaluate(buy(41), ctx(limits=lim))
    assert failed(d) == {"max_order_notional"} and "2 x equity 1000" in (d.reason or "")
    # position 1.2 M = 2,400: 30 held + 20 more = $2,500 > 2,400
    held = {"BTCUSD": PositionView("BTCUSD", 30)}
    assert "max_position_notional" in failed(evaluate(buy(20), ctx(limits=lim, positions=held)))
    # exposure and the group cap 1.5 M = 3,000: ETH $1,800 + BTC $1,250 = 3,050
    both = {"ETHUSD": PositionView("ETHUSD", 60)}
    f = failed(evaluate(buy(25), ctx(limits=lim, positions=both)))
    assert f == {"max_total_exposure", "correlation_group.majors"}
    # the caps follow the equity: half the equity, half the order
    assert "max_order_notional" in failed(
        evaluate(buy(40), ctx(limits=lim, equity_now=Decimal(500)))
    )
    # unknown equity fails closed
    assert "equity_limits" in failed(evaluate(buy(1), ctx(limits=lim, equity_now=None)))


def test_daily_loss_as_a_share_of_the_day_start_equity():
    lim = RiskLimits(max_daily_loss=Decimal(10_000), daily_loss_pct=Decimal(5))  # 5% of 1,000
    assert evaluate(buy(), ctx(limits=lim, equity_now=Decimal(951))).approved  # lost 49
    d = evaluate(buy(), ctx(limits=lim, equity_now=Decimal(950)))  # lost 50 = the cap
    assert failed(d) == {"daily_loss"} and "50.00" in (d.reason or "")


def test_losing_hours_block_your_new_risk_only():
    from datetime import UTC, datetime

    at_22_ist = datetime(2026, 12, 20, 16, 40, tzinfo=UTC)  # 22:10 IST
    lim = RiskLimits(bad_hours="22-23", bad_hours_mode="block")
    d = evaluate(buy(), ctx(limits=lim, now=at_22_ist))
    assert not d.approved and "bad_hours" in failed(d) and "22:00 IST" in (d.reason or "")
    # warn mode is the ticket's job: Risk lets it through; other hours are fine
    assert evaluate(buy(), ctx(limits=lim.model_copy(update={"bad_hours_mode": "warn"}),
                               now=at_22_ist)).approved  # fmt: skip
    assert evaluate(buy(), ctx(limits=lim, now=datetime(2026, 12, 20, 6, 0, tzinfo=UTC))).approved
    # closing is always allowed, and bots / strategies are not yours
    pos = {"BTCUSD": PositionView("BTCUSD", 5)}
    assert evaluate(sell(1, reduce_only=True, kind="market"),
                    ctx(limits=lim, now=at_22_ist, positions=pos)).approved  # fmt: skip
    bot = OrderIntent.create("strategy:ob_bands", Action.PLACE, "BTCUSD", side="buy", size=1,
                             limit_price="50000")  # fmt: skip
    assert evaluate(bot, ctx(limits=lim, now=at_22_ist)).approved


def test_stop_too_close_is_refused():
    # 0.05% of 50,000 = 25: a stop 10 away is inside the spread and noise
    d = evaluate(buy(bracket_stop_loss_price="49990"), ctx())
    assert not d.approved and "min_stop_distance" in failed(d) and "0.020%" in (d.reason or "")
    assert evaluate(buy(bracket_stop_loss_price="49900"), ctx()).approved
    off = RiskLimits(min_stop_pct=Decimal(0))
    assert evaluate(buy(bracket_stop_loss_price="49990"), ctx(limits=off)).approved
    # strategy runner entries place their own exchange stop: exempt
    run = OrderIntent.create("strategy:ob_bands", Action.PLACE, "BTCUSD", side="buy", size=1,
                             limit_price="50000", bracket_stop_loss_price="49990")  # fmt: skip
    assert evaluate(run, ctx()).approved


def test_reward_risk_measured_from_the_price_now():
    lim = RiskLimits(min_rr=Decimal("1.5"))
    # market buy at the 50,000 mark, stop 49,500 (500), target 50,600 (600): 1.2 < 1.5
    d = evaluate(buy(kind="market", bracket_stop_loss_price="49500",
                     bracket_take_profit_price="50600"), ctx(limits=lim))  # fmt: skip
    assert not d.approved and "min_reward_risk" in failed(d) and "1.20" in (d.reason or "")
    ok = buy(kind="market", bracket_stop_loss_price="49500", bracket_take_profit_price="51000")
    assert evaluate(ok, ctx(limits=lim)).approved
    # a short the same way; off (0) never checks
    short = sell(kind="market", bracket_stop_loss_price="50500", bracket_take_profit_price="49600")
    assert "min_reward_risk" in failed(evaluate(short, ctx(limits=lim)))
    assert evaluate(short, ctx()).approved


def test_daily_loss_counts_what_the_stops_would_lose():
    lim = RiskLimits(max_daily_loss=Decimal(100), daily_loss_at_stops=True)
    # lost 40 today; a 20-contract long ($1,000 at 50k) with its stop 2% away loses 20 more
    pos = {"BTCUSD": PositionView("BTCUSD", 20, None, Decimal(50000), Decimal(49000))}
    c = ctx(limits=lim, positions=pos, equity_now=Decimal(960))
    # this order: 30 contracts ($1,500), stop 2% away = 30: 40 + 20 + 30 = 90 < 100
    assert evaluate(buy(30, bracket_stop_loss_price="49000"), c).approved
    # 50 contracts: 40 + 20 + 50 = 110 >= 100
    d = evaluate(buy(50, bracket_stop_loss_price="49000"), c)
    assert not d.approved and "daily_loss_at_stops" in failed(d)
    # a position with no stop counts default_stop_pct (0.5%): 1,000 x 0.5% = 5
    nostop = {"BTCUSD": PositionView("BTCUSD", 20, None, Decimal(50000), None)}
    assert evaluate(
        buy(50, bracket_stop_loss_price="49000"),
        ctx(limits=lim, positions=nostop, equity_now=Decimal(960)),
    ).approved
    # off (default): only the loss so far counts; closing always works
    assert evaluate(buy(50, bracket_stop_loss_price="49000"),
                    ctx(positions=pos, equity_now=Decimal(960))).approved  # fmt: skip
    assert evaluate(sell(20, reduce_only=True, kind="market"), c).approved


def test_position_risk_cap_counts_the_whole_position():
    """1 % of $1,000 = $10 at the stop. 1 contract x $500 of stop = $0.50."""
    block = RiskLimits(position_risk_mode="block", max_position_notional=Decimal(10**6),
                       max_order_notional=Decimal(10**6), max_total_exposure=Decimal(10**6),
                       correlation_groups={})  # fmt: skip
    stop = {"bracket_stop_loss_price": "49500"}
    assert evaluate(buy(size=20, **stop), ctx(limits=block)).approved
    assert failed(evaluate(buy(size=30, **stop), ctx(limits=block))) == {"position_risk"}
    # adding to a position: what is open counts too
    held = {"BTCUSD": PositionView("BTCUSD", 15, None, Decimal(50000), Decimal(49500))}
    assert "position_risk" in failed(
        evaluate(buy(size=10, **stop), ctx(limits=block, positions=held))
    )
    assert evaluate(buy(size=5, **stop), ctx(limits=block, positions=held)).approved
    # a stop already past the entry risks nothing more
    safe = {"BTCUSD": PositionView("BTCUSD", 15, None, Decimal(48000), Decimal(49000))}
    assert evaluate(buy(size=20, **stop), ctx(limits=block, positions=safe)).approved
    # resting orders on the same side count (default stop distance, 0.5 %)
    rest = [OpenOrderView(1, "BTCUSD", Side.BUY, 15, Decimal(50000))]
    assert "position_risk" in failed(
        evaluate(buy(size=20, **stop), ctx(limits=block, open_orders=rest))
    )
    # getting out is never blocked; warn and off never refuse
    big = {"BTCUSD": PositionView("BTCUSD", 900, None, Decimal(50000), None)}
    out = sell(size=400, kind="market", reduce_only=True)
    assert evaluate(out, ctx(limits=block, positions=big)).approved
    for mode in ("warn", "off"):
        lim = block.model_copy(update={"position_risk_mode": mode})
        assert evaluate(buy(size=30, **stop), ctx(limits=lim)).approved
    # fail closed when the equity is unknown
    assert "position_risk" in failed(evaluate(buy(**stop), ctx(limits=block, equity_now=None)))


def test_position_risk_warns_by_default():
    assert RiskLimits().position_risk_mode == "warn" and RiskLimits().max_position_risk_pct == 1

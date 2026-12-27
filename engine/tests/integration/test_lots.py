from decimal import Decimal as D

from engine.common.trading import lots


def test_lots_for_a_dollar():
    gold = D("0.001")
    assert lots.lots_for(D(1), D(1), gold) == 1000
    assert lots.lots_for(D(1), D("0.01"), gold) == 100_000
    assert lots.lots_for(D(5), D(7), gold) == 715  # rounded up: at least $5


def test_checked_on_an_open_position():
    # 500 lots long from 3600, now 3630: Delta says +$15
    assert lots.measured(D(500), D(3600), D(3630), D(15)) == D("0.001")
    assert lots.measured(D(-500), D(3600), D(3630), D(-15)) == D("0.001")
    assert lots.measured(D(500), D(3600), D("3600.5"), D("0.25")) is None  # too close to tell
    assert lots.measured(None, None, None, None) is None


async def test_facts(pg_pool):
    from engine.common import jsonx

    raw = {
        "contract_unit_currency": "XAUT",
        "notional_type": "vanilla",
        "position_size_limit": 52000,
    }
    await pg_pool.execute("DELETE FROM products WHERE symbol = 'XAUTUSD'")
    await pg_pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (131253, 'XAUTUSD', 'perpetual_futures', 'live', 0.01, 0.001, $1::jsonb)",
        jsonx.dumps(raw).decode(),
    )
    await pg_pool.execute("DELETE FROM positions")
    said = lots.text(await lots.facts(pg_pool, "XAUTUSD"))
    assert "1,000 lots when the price moves $1.00, 100,000 lots when it moves $0.01" in said
    assert "more than Delta's 52,000 lot limit" in said and "open position" not in said
    for upnl, ok in ((15, True), (150, False)):  # Delta's own profit agrees, or is ten times off
        await pg_pool.execute(
            "INSERT INTO positions (symbol, size, entry_price, mark_price, unrealized_pnl, raw)"
            " VALUES ('XAUTUSD', 500, 3600, 3630, $1, '{}') ON CONFLICT (symbol) DO UPDATE SET"
            " unrealized_pnl = EXCLUDED.unrealized_pnl",
            upnl,
        )
        assert (await lots.facts(pg_pool, "XAUTUSD"))["checked"] is ok

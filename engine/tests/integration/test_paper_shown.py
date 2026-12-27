"""Paper trades are shown at one fixed size per symbol (migration 0080); live ones as they are."""

from decimal import Decimal as D

import pytest

from engine.agents.setups.bot import Bot, open_paper_trade
from engine.common.trading.streams import ALERTS


async def product(pool, symbol, cv):
    await pool.execute(
        "INSERT INTO products (id, symbol, contract_type, tick_size, contract_value, state, raw)"
        " VALUES ($1, $2, 'perpetual_futures', 0.01, $3, 'live', '{}')"
        " ON CONFLICT DO NOTHING",
        abs(hash(symbol)) % 100_000, symbol, D(cv),
    )  # fmt: skip


async def trade(pool, symbol, mode, size, risk, pnl):
    return await pool.fetchval(
        "INSERT INTO bot_trades (setup_id, strategy, symbol, side, mode, size, entry, stop_loss,"
        " take_profit, risk_usd, pnl_usd, fees_usd, filled_at, closed_at, result) VALUES"
        " ($1, 'ob_bands', $2, 'buy', $3, $4, 4000, 3990, 4020, $5, $6, 0.5, now(), now(), 'tp')"
        " RETURNING id",
        f"{symbol}:{mode}:{size}", symbol, mode, size, D(risk), D(pnl),
    )  # fmt: skip


@pytest.mark.parametrize(
    ("symbol", "cv", "size", "lots", "pnl"),
    [
        ("XAUTUSD", "0.001", 1000, 10000, D(37)),  # a tenth before: 3.7 -> 37
        ("BTCUSD", "0.001", 200, 1000, D("18.5")),
        ("ETHUSD", "0.01", 50, 100, D("7.4")),  # any other: one whole coin
    ],
)
async def test_paper_is_scaled_and_r_is_not(pg_pool, symbol, cv, size, lots, pnl):
    await product(pg_pool, symbol, cv)
    tid = await trade(pg_pool, symbol, "paper", size, "10", "3.7")
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades_shown WHERE id = $1", tid)
    assert t["size"] == lots and t["pnl_usd"] == pnl
    assert t["pnl_usd"] / t["risk_usd"] == D("0.37")
    raw = await pg_pool.fetchrow("SELECT * FROM bot_trades WHERE id = $1", tid)
    assert raw["size"] == size and raw["pnl_usd"] == D("3.7")
    assert set(raw.keys()) == set(t.keys())  # a new column has to be in the view too


async def test_a_live_trade_is_its_real_size_and_money(pg_pool):
    await product(pg_pool, "XAUTUSD", "0.001")
    tid = await trade(pg_pool, "XAUTUSD", "live", 40, "10", "3.7")
    t = await pg_pool.fetchrow("SELECT * FROM bot_trades_shown WHERE id = $1", tid)
    assert (t["size"], t["risk_usd"], t["pnl_usd"], t["fees_usd"]) == (40, 10, D("3.7"), D("0.5"))


async def test_alerts_say_the_shown_size_and_the_book_keeps_its_own(pg_pool, bus):
    await product(pg_pool, "XAUTUSD", "0.001")
    t = await open_paper_trade(
        pg_pool, bus, "ob_bands", "XAUTUSD", "buy", 500, D(4000), D(3990), D(4020), "s1"
    )
    assert t["size"] == 500 and t["risk_usd"] == 5  # what the runner manages
    done = await Bot(pg_pool, bus).close_trade(t, "tp", D(4020))
    assert done["pnl"] == D("8.598")  # $10 less fees
    msgs = {k: m for _, k, m in await bus.read(ALERTS)}
    assert "LONG 10000 XAUTUSD" in msgs["bot.open"]["title"]
    assert msgs["bot.open"]["risk"] == "$100.00"
    assert D(msgs["bot.close"]["pnl"]) == D("171.96") and msgs["bot.close"]["size"] == 10000

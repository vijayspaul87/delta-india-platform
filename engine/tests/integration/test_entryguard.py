"""Automated entries wait for big news and stop after a bad day (bot and strategies)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from engine.common.trading.entryguard import breaker_trip, entry_block
from engine.common.trading.limits import RiskLimits

LIM = RiskLimits()  # defaults: 30 min blackout, 4 losses in a row, -3R a day


def test_breaker_rules() -> None:
    loss, win = (D(-2), D(5)), (D(10), D(5))  # -0.4R / +2R
    assert breaker_trip([loss] * 3, LIM) is None
    assert "4 losses in a row" in breaker_trip([win, loss, loss, loss, loss], LIM)
    assert breaker_trip([loss, loss, loss, win, loss], LIM) is None  # a win breaks the run
    assert "-3.0R today" in breaker_trip([(D("-7.5"), D(5)), (D("-7.5"), D(5))], LIM)
    off = RiskLimits(breaker_losses=0, breaker_daily_r=D(0))
    assert breaker_trip([loss] * 10, off) is None


async def test_news_blackout_and_breaker(pg_pool):
    now = datetime.now(UTC).replace(microsecond=0)
    await pg_pool.execute(
        "INSERT INTO econ_events (id, title, country, at, impact) VALUES"
        " ('e1', 'CPI m/m', 'USD', $1, 'High'), ('e2', 'Crude Oil', 'USD', $2, 'Medium')",
        now + timedelta(minutes=20),
        now + timedelta(minutes=5),
    )
    why = await entry_block(pg_pool, LIM, "ob_zones_7m", "paper", now)
    assert why and why.startswith("news blackout: US CPI m/m")
    later = now + timedelta(minutes=55)  # 35 min after CPI: clear (Medium ones never block)
    assert await entry_block(pg_pool, LIM, "ob_zones_7m", "paper", later) is None
    for i in range(4):
        await pg_pool.execute(
            "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
            " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd)"
            " VALUES ('paper','ob_zones_7m','BTCUSD','buy',10,50000,49700,50600,5,$1,"
            " $2, $2, 'sl', -5)",
            f"l{i}",
            later - timedelta(minutes=10 - i),
        )
    # paper takes every trade it can: no circuit breaker there
    assert await entry_block(pg_pool, LIM, "ob_zones_7m", "paper", later) is None
    await pg_pool.execute("UPDATE bot_trades SET mode = 'live'")
    why = await entry_block(pg_pool, LIM, "ob_zones_7m", "live", later)
    assert why and why.startswith("circuit breaker: 4 losses in a row")
    assert await entry_block(pg_pool, LIM, "mtf_trend", "live", later) is None  # per strategy

"""Automated entries wait for big news, stop after a bad day and stop fighting the move
(bot, strategies, idea paper trades, autopilot)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

from engine.common.trading.entryguard import (
    block_stats,
    breaker_trip,
    entry_block,
    lab_guard,
    log_block,
    resolve_blocks,
    side_guard,
)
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


async def loss(pool, sym, side, at, strategy="ob_zones_7m", pnl=-5, tag=""):
    await pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, opened_at, closed_at, result, pnl_usd)"
        " VALUES ('paper',$1,$2,$3,10,50000,49700,50600,5,$4,$5,$5,'sl',$6)",
        strategy, sym, side, f"{strategy}{tag}{at.timestamp()}", at, D(pnl),
    )  # fmt: skip


async def test_side_cooldown_after_three_losses_on_a_side(pg_pool):
    now = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
    # three losing longs in 6 h, from three strategies: longs wait 4 h after the last
    await loss(pg_pool, "BTCUSD", "buy", now - timedelta(hours=5), "ob_zones_7m")
    await loss(pg_pool, "BTCUSD", "buy", now - timedelta(hours=2), "autopilot")
    assert await side_guard(pg_pool, "BTCUSD", "buy", now) is None  # two are not enough
    await loss(pg_pool, "BTCUSD", "buy", now - timedelta(hours=1), "pullback")
    why = await side_guard(pg_pool, "BTCUSD", "buy", now)
    assert why and why.startswith("side cooldown: 3 losing BTCUSD longs")
    assert "until 15:00 UTC" in why
    why = await entry_block(pg_pool, LIM, "mtf_trend", "paper", now, "BTCUSD", "buy")
    assert why and why.startswith("side cooldown")  # paper too, any strategy
    assert await side_guard(pg_pool, "BTCUSD", "sell", now) is None  # the other side trades
    assert await side_guard(pg_pool, "XAUTUSD", "buy", now) is None  # per symbol
    assert await side_guard(pg_pool, "BTCUSD", "buy", now + timedelta(hours=3, minutes=1)) is None
    # a win does not count as a loss
    await loss(pg_pool, "BTCUSD", "sell", now - timedelta(hours=3), pnl=4)
    await loss(pg_pool, "BTCUSD", "sell", now - timedelta(hours=2))
    await loss(pg_pool, "BTCUSD", "sell", now - timedelta(hours=1))
    assert await side_guard(pg_pool, "BTCUSD", "sell", now) is None


async def test_reversal_lock_holds_the_other_side_until_a_1h_close_beyond_the_stop(pg_pool):
    t0 = datetime(2026, 12, 18, 10, 5, tzinfo=UTC)
    await pg_pool.execute(
        "INSERT INTO alert_log (ts, severity, kind, title, channels, payload) VALUES"
        " ($1, 'info', 'signal.reversal', 'Trend reversal UP? BTCUSD', '{}'::jsonb,"
        " jsonb_build_object('symbol', 'BTCUSD', 'side', 'buy', 'stop', 49500))",
        t0,
    )
    now = t0 + timedelta(hours=1)
    why = await entry_block(pg_pool, LIM, "ob_zones_7m", "live", now, "BTCUSD", "sell")
    assert why and why.startswith("reversal lock: trend reversal UP on BTCUSD")
    assert await side_guard(pg_pool, "BTCUSD", "buy", now) is None  # longs are fine
    assert await side_guard(pg_pool, "XAUTUSD", "sell", now) is None
    # a dip below the stop inside the hour is not a 1h close: still locked
    for ts, close in ((datetime(2026, 12, 18, 11, 30, tzinfo=UTC), 49400),
                      (datetime(2026, 12, 18, 11, 59, tzinfo=UTC), 49600)):  # fmt: skip
        await pg_pool.execute(
            "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, source)"
            " VALUES ('BTCUSD', '1m', $1, $2, $2, $2, $2, 'test')",
            ts, D(close),
        )  # fmt: skip
    later = datetime(2026, 12, 18, 12, 10, tzinfo=UTC)
    assert await side_guard(pg_pool, "BTCUSD", "sell", later) is not None
    # the 12:00-13:00 candle closes below the stop: the reversal failed, sells are free
    await pg_pool.execute(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, source)"
        " VALUES ('BTCUSD', '1m', $1, 49450, 49450, 49450, 49450, 'test')",
        datetime(2026, 12, 18, 12, 59, tzinfo=UTC),
    )
    assert await side_guard(pg_pool, "BTCUSD", "sell", later + timedelta(hours=1)) is None
    # and without that close the lock ends after 24 h
    await pg_pool.execute("DELETE FROM candles")
    assert await side_guard(pg_pool, "BTCUSD", "sell", t0 + timedelta(hours=23)) is not None
    assert await side_guard(pg_pool, "BTCUSD", "sell", t0 + timedelta(hours=24, minutes=1)) is None


async def test_bounce_filter_blocks_shorts_logs_and_scores_them(pg_pool):
    now = datetime(2026, 12, 19, 2, 0, tzinfo=UTC)
    # 40 days of steady fall from 60,000 to 44,000, then an 8 h bounce to about 45,800
    await pg_pool.execute(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, source)"
        " SELECT 'BTCUSD', '1m', t, p, p + 5, p - 5, p, 'test' FROM ("
        "  SELECT t, CASE WHEN t < $1::timestamptz - interval '8 hours'"
        "   THEN 60000 - 16000 * extract(epoch FROM t - ($1 - interval '40 days'))"
        "        / extract(epoch FROM interval '40 days' - interval '8 hours')"
        "   ELSE 44000 + 1800 * extract(epoch FROM t - ($1 - interval '8 hours'))"
        "        / extract(epoch FROM interval '8 hours') END AS p"
        "  FROM generate_series($1::timestamptz - interval '40 days',"
        "   $1::timestamptz - interval '1 minute',"
        "   interval '1 minute') t) x",
        now,
    )
    plan = (45_790.0, 46_100.0, 45_170.0)
    why = await entry_block(pg_pool, LIM, "ob_zones_7m", "paper", now, "BTCUSD", "sell", plan)
    assert why and why.startswith("bounce filter: up"), why
    assert await side_guard(pg_pool, "BTCUSD", "buy", now) is None  # longs are not held
    # each blocked signal is logged once, with its plan
    await entry_block(pg_pool, LIM, "ob_zones_7m", "paper", now, "BTCUSD", "sell", plan)
    rows = await pg_pool.fetch("SELECT * FROM entry_blocks")
    assert len(rows) == 1 and rows[0]["guard"] == "bounce filter"
    assert rows[0]["strategy"] == "ob_zones_7m" and float(rows[0]["stop_loss"]) == 46_100
    # a second blocked short (another strategy) whose target would have come first
    await log_block(pg_pool, "autopilot", "paper", "BTCUSD", "sell", why,
                    (45_700.0, 46_300.0, 45_000.0), now)  # fmt: skip
    # afterwards price spikes to 46,200 (the first one's stop, not the second's), then dumps
    for i, px in enumerate((46_000, 46_200, 45_500, 44_900)):
        await pg_pool.execute(
            "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, source)"
            " VALUES ('BTCUSD', '1m', $1, $2::numeric, $2::numeric + 1, $2::numeric - 1, $2,"
            " 'test')",
            now + timedelta(minutes=5 + i), D(px),
        )  # fmt: skip
    assert await resolve_blocks(pg_pool, now + timedelta(hours=1)) == 2
    got = dict(await pg_pool.fetch("SELECT strategy, outcome FROM entry_blocks"))
    assert got == {"ob_zones_7m": "sl", "autopilot": "tp"}  # one loss saved, one win missed
    (st,) = await block_stats(pg_pool, 3650)
    assert (st["guard"], st["blocked"], st["saved"], st["missed"]) == ("bounce filter", 2, 1, 1)
    # a block that hits neither in 3 days is scored 'none'
    await log_block(pg_pool, "pullback", "paper", "BTCUSD", "sell", why,
                    (45_000.0, 47_000.0, 41_000.0), now + timedelta(hours=2))  # fmt: skip
    assert await resolve_blocks(pg_pool, now + timedelta(hours=3)) == 0
    assert await resolve_blocks(pg_pool, now + timedelta(hours=75)) == 1


async def test_bounce_filter_upside_down_holds_longs_in_an_uptrend(pg_pool):
    now = datetime(2026, 12, 19, 2, 0, tzinfo=UTC)
    # 40 days of steady rise from 44,000 to 60,000, then an 8 h drop to about 58,200
    await pg_pool.execute(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, source)"
        " SELECT 'XAUTUSD', '1m', t, p, p + 1, p - 1, p, 'test' FROM ("
        "  SELECT t, CASE WHEN t < $1::timestamptz - interval '8 hours'"
        "   THEN 44000 + 16000 * extract(epoch FROM t - ($1 - interval '40 days'))"
        "        / extract(epoch FROM interval '40 days' - interval '8 hours')"
        "   ELSE 60000 - 1800 * extract(epoch FROM t - ($1 - interval '8 hours'))"
        "        / extract(epoch FROM interval '8 hours') END AS p"
        "  FROM generate_series($1::timestamptz - interval '40 days',"
        "   $1::timestamptz - interval '1 minute',"
        "   interval '1 minute') t) x",
        now,
    )
    why = await side_guard(pg_pool, "XAUTUSD", "buy", now)
    assert why and why.startswith("bounce filter: down") and "no longs" in why, why
    assert await side_guard(pg_pool, "XAUTUSD", "sell", now) is None


def lab_row(strategy, label, verdict, avg, h1, h2, trades=100, sym="BTCUSD"):
    return {"strategy": strategy, "label": label, "symbol": sym, "trades": trades,
            "avg_r": avg, "h1": h1, "h2": h2, "verdict": verdict}  # fmt: skip


async def test_lab_verdict_pauses_what_the_backtest_proved_losing(pg_pool):
    from engine.common import jsonx

    now = datetime(2026, 12, 19, 6, 0, tzinfo=UTC)
    rows = [
        lab_row("frvp_poc", "FRVP POC retest (2R)", "losing", -0.40, -0.36, -0.43, 467),
        lab_row("confluence", "Confluence (30m, 2R)", "losing", -0.16, -0.04, -0.28, 175),
        lab_row("ob_bands", "OB bands", "promising", 0.58, 0.73, 0.44, 93),
        lab_row("pullback", "Autopilot: pullback in the 4h trend", "losing", -0.19, -0.14, -0.25),
        lab_row("missed_retest", "Missed: retest (2R)", "losing", -0.1, 0.05, -0.3),  # one half up
    ]
    await pg_pool.execute(
        "INSERT INTO jarvis_backtests (created_by, source, days, symbols, status, finished_at,"
        " rows) VALUES ('owner', 'delta', 365, '{BTCUSD}', 'done', $1, $2::jsonb)",
        now - timedelta(hours=2),
        jsonx.dumps(rows).decode(),
    )
    plan = (45_000.0, 44_700.0, 45_600.0)
    why = await entry_block(pg_pool, LIM, "frvp_poc", "paper", now, "BTCUSD", "buy", plan)
    assert why and why.startswith("lab verdict: FRVP POC retest (2R) lost on BTCUSD")
    assert "-0.40R over 467 trades" in why
    blk = await pg_pool.fetchrow("SELECT guard, strategy FROM entry_blocks")
    assert tuple(blk) == ("lab verdict", "frvp_poc")  # still measured after the pause
    # live too: the run lost in both halves of a year
    assert await entry_block(pg_pool, LIM, "confluence", "live", now, "BTCUSD", "sell")
    # promising, one half positive, another symbol, no row: trade on
    assert await entry_block(pg_pool, LIM, "ob_bands", "paper", now, "BTCUSD", "buy") is None
    assert await lab_guard(pg_pool, "missed_retest", "BTCUSD", now) is None
    assert await lab_guard(pg_pool, "frvp_poc", "XAUTUSD", now) is None
    assert await lab_guard(pg_pool, "mtf_trend", "BTCUSD", now) is None
    # the autopilot's own pullback row stops only the autopilot (the bot has a 'pullback')
    assert await entry_block(pg_pool, LIM, "pullback", "paper", now, "BTCUSD", "buy") is None
    assert await lab_guard(pg_pool, "pullback", "BTCUSD", now, autopilot=True)
    # a newer run that no longer says losing lifts it; a run over 30 days old is ignored
    rows[0] = lab_row("frvp_poc", "FRVP POC retest (2R)", "not proven", 0.05, 0.1, 0.02)
    await pg_pool.execute(
        "INSERT INTO jarvis_backtests (created_by, source, days, symbols, status, finished_at,"
        " rows) VALUES ('owner', 'bybit', 730, '{BTCUSD,XAUTUSD}', 'done', $1, $2::jsonb)",
        now - timedelta(hours=1),
        jsonx.dumps(rows).decode(),
    )
    assert await lab_guard(pg_pool, "frvp_poc", "BTCUSD", now) is None
    assert await lab_guard(pg_pool, "confluence", "BTCUSD", now + timedelta(days=31)) is None

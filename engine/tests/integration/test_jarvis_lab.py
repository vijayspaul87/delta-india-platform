"""The backtest lab on a real database: queueing checks the input, the data and one-run-at-a-time;
a run tests every strategy on each symbol and stores ranked results; the agent starts queued runs
in a process and posts the result; Jarvis's backtest_all tool queues one."""

import math
from datetime import UTC, datetime, timedelta

import pytest

from engine.agents.jarvis import JarvisAgent
from engine.common.trading.streams import ALERTS
from engine.jarvis import lab
from engine.jarvis import tools as T
from engine.tests.integration.test_jarvis_agent import FakeClaude, settings


async def history(pool, name, days, base):
    end = datetime.now(UTC).replace(second=0, microsecond=0)
    n = days * 1440
    rows = []
    for i in range(n):
        px = base * (1 + 0.03 * math.sin(i / 900) + 0.006 * math.sin(i / 47))
        rows.append((name, end - timedelta(minutes=n - i), px, px * 1.0004, px * 0.9996, px))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
        " source) VALUES ($1, '1m', false, $2, $3, $4, $5, $6, 1, 'bybit')",
        rows,
    )


@pytest.fixture(autouse=True)
def no_download(monkeypatch):
    """Never the real archive in tests."""
    calls = []

    async def load(pool, syms, since):
        calls.append((syms, since))
        return 0

    monkeypatch.setattr("engine.scripts.bybit_history.load", load)
    return calls


async def test_queue_checks_input_data_and_one_at_a_time(pg_pool):
    with pytest.raises(ValueError, match="backfill"):
        await lab.queue(pg_pool, "u", "delta")
    with pytest.raises(ValueError, match="days"):
        await lab.queue(pg_pool, "u", "delta", 800)
    with pytest.raises(ValueError, match="symbols"):
        await lab.queue(pg_pool, "u", "bybit", 90, ["ETHUSD"])
    await history(pg_pool, "BYBIT:BTCUSD", 2, 50_000)
    rid, msg = await lab.queue(pg_pool, "u", "bybit")
    assert msg.startswith(f"Started backtest #{rid}: every strategy on 2 years of Bybit history")
    assert "First it loads missing Bybit history (BTCUSD: 76" in msg and "XAUTUSD: 770 days" in msg
    row = await pg_pool.fetchrow("SELECT * FROM jarvis_backtests WHERE id = $1", rid)
    assert (
        row["symbols"] == ["BTCUSD", "XAUTUSD"] and row["days"] == 730 and row["status"] == "queued"
    )
    with pytest.raises(lab.Busy, match=f"#{rid} is still queued"):
        await lab.queue(pg_pool, "u", "bybit")


async def test_run_tests_every_strategy_and_ranks(pg_pool, monkeypatch):
    monkeypatch.setattr(lab, "WARMUP_DAYS", 2)
    await history(pg_pool, "BYBIT:BTCUSD", 12, 50_000)
    await history(pg_pool, "BYBIT:XAUTUSD", 3, 4_000)  # too short: no data
    rid, _ = await lab.queue(pg_pool, "u", "bybit", 8)
    text = await lab.run(pg_pool, rid)
    r = await lab.latest(pg_pool)
    assert r["id"] == rid and r["status"] == "done" and r["summary"] == text
    rows = r["rows"]
    assert len(rows) == 38  # 19 strategies x 2 symbols
    btc = [x for x in rows if x["symbol"] == "BTCUSD"]
    assert {x["strategy"] for x in btc} == {"mtf_trend", "ob_bands", "ob_zones_7m", "ob_zones_tp",
                                            "autopilot:pullback", "autopilot:countertrend",
                                            "frvp_poc", "confluence", "confluence_strong",
                                            "missed_near", "missed_reversal", "missed_retest",
                                            "missed_failed", "club_pullback", "confluence_wide",
                                            "smc_15m", "smc_60m",
                                            "smc_240m", "smc_60m_trend"}  # fmt: skip
    assert all(x["verdict"] != "no data" for x in btc)
    assert all(x["verdict"] == "no data" for x in rows if x["symbol"] == "XAUTUSD")
    assert [lab.VERDICTS.index(x["verdict"]) for x in rows] == sorted(
        lab.VERDICTS.index(x["verdict"]) for x in rows
    )
    assert text.startswith(f"Backtest #{rid}: 19 strategy runs on 8 days of Bybit history")
    assert await pg_pool.fetchval("SELECT count(*) FROM order_intents") == 0
    assert await lab.run(pg_pool, rid) == "not queued"  # never twice


async def test_a_run_loads_missing_history_first_and_never_says_done_with_nothing(
    pg_pool, no_download, monkeypatch
):
    monkeypatch.setattr(lab, "WARMUP_DAYS", 2)
    rid, _ = await lab.queue(pg_pool, "u", "bybit", 8, ["BTCUSD"])
    assert (await lab.run(pg_pool, rid)).startswith("failed: nothing was tested")
    assert no_download[0][0] == ["BTCUSD"]  # it tried to load it
    r = await lab.latest(pg_pool, rid)
    assert r["status"] == "failed" and "bybit-load" in r["error"]
    await history(pg_pool, "BYBIT:BTCUSD", 11, 50_000)
    assert await lab.missing_days(pg_pool, "BTCUSD", 8) == 0  # nothing to load again


class Proc:
    returncode: int | None = None


async def test_agent_runs_queued_backtests_and_posts(pg_pool, bus, monkeypatch):
    started: list[tuple] = []
    proc = Proc()

    async def fake_exec(*args):
        started.append(args)
        return proc

    monkeypatch.setattr("engine.agents.jarvis.asyncio.create_subprocess_exec", fake_exec)
    await history(pg_pool, "BYBIT:BTCUSD", 1, 50_000)
    agent = JarvisAgent(settings(), pg_pool, bus, client=FakeClaude([]))
    assert await agent.keep_lab(now=100) is None  # nothing queued
    out = await T.run_tool(T.Ctx(pg_pool, bus), "backtest_all", {"days": 365})
    assert out[0] == "safe" and out[1].startswith("Started backtest #")
    rid = await pg_pool.fetchval("SELECT max(id) FROM jarvis_backtests")
    assert (await T.run_tool(T.Ctx(pg_pool, bus), "backtest_all", {}))[1].startswith(
        f"Backtest #{rid} is still queued"
    )
    assert await agent.keep_lab(now=200) is None
    assert started[0][1:] == ("-m", "engine.jarvis.lab", str(rid))
    assert await agent.keep_lab(now=202) is None  # checked every 5 s
    assert await agent.keep_lab(now=210) is None  # still running
    await pg_pool.execute(  # the process: marks it running, then dies
        "UPDATE jarvis_backtests SET status = 'running' WHERE id = $1", rid
    )
    proc.returncode = 1
    assert await agent.keep_lab(now=220) == rid
    r = await lab.latest(pg_pool, rid)
    assert r["status"] == "failed" and "process stopped" in r["error"]
    sent = [e for e in await bus.redis.xrange(bus.prefix + ALERTS)]
    assert any(b"jarvis.backtest" in v for _, f in sent for v in f.values())
    res = await T.run_tool(T.Ctx(pg_pool, bus), "backtest_results", {})
    assert res[0] == "read" and f"Backtest #{rid} failed" in res[1]

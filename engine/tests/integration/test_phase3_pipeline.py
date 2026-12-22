"""Phase 3 acceptance, end to end against the fake exchange: CLI -> Risk -> Execution -> Delta.

Runs the real Risk, Execution and Reconciliation agents and drives them with the real CLI.
The same checks are then repeated by hand on demo.delta.exchange
(docs/archive/phase3-acceptance.md).
"""

import asyncio
from datetime import UTC, datetime

import pytest
from redis.asyncio import Redis

from engine.agents.execution.agent import ExecutionAgent
from engine.agents.reconciliation.agent import ReconciliationAgent
from engine.agents.risk.agent import RiskAgent
from engine.common.bus import RedisBus
from engine.common.config import Settings
from engine.common.delta.client import DeltaClient
from engine.common.products import ProductCache
from engine.common.secrets import DeltaCredentials, KeyKind
from engine.common.trading.state import add_wallet_snapshot
from engine.scripts import trade
from engine.tests.fakes.fake_delta import PRODUCTS, FakeDelta
from engine.tests.integration.conftest import PG_DSN, REDIS_URL, _dsn_with_db


@pytest.fixture
async def platform(pg_pool, bus, monkeypatch):
    fake = FakeDelta()
    trade_c = DeltaClient("https://fake", DeltaCredentials(KeyKind.TRADE, "t", "t"), transport=fake)
    read_c = DeltaClient("https://fake", DeltaCredentials(KeyKind.READ, "r", "r"), transport=fake)
    pc = ProductCache()
    pc.load(PRODUCTS)
    risk = RiskAgent(pg_pool, bus, None, products=pc, health_interval_s=0.2)
    exe = ExecutionAgent(
        pg_pool,
        bus,
        trade_c,
        products=pc,
        heartbeat_ttl_ms=600,
        lookup_delay_s=0.01,
        kill_settle_s=0.01,
        health_interval_s=0.2,
    )
    recon = ReconciliationAgent(pg_pool, bus, read_c, interval_s=0.2, health_interval_s=0.2)

    # market data the Risk agent needs: fresh mark prices and equity
    async def marks():
        while True:
            for sym, px in fake.marks.items():
                await pg_pool.execute(
                    "INSERT INTO mark_prices (ts, symbol, price) VALUES ($1,$2,$3)"
                    " ON CONFLICT DO NOTHING", datetime.now(UTC), sym, px,
                )  # fmt: skip
            await asyncio.sleep(0.2)

    await add_wallet_snapshot(pg_pool, [{"asset_symbol": "USD", "balance": "1000"}])
    tasks = [asyncio.create_task(x) for x in (risk.run(), exe.run(), recon.run(), marks())]

    # the CLI reads its DSNs from settings: point it at this test's database + redis prefix
    db = await pg_pool.fetchval("SELECT current_database()")
    settings = Settings(postgres_dsn=_dsn_with_db(PG_DSN, db), redis_url="redis://unused")
    monkeypatch.setattr(trade, "get_settings", lambda: settings)
    monkeypatch.setattr(
        trade.RedisBus, "from_url",
        classmethod(lambda cls, url, **kw: RedisBus(Redis.from_url(REDIS_URL), prefix=bus.prefix)),
    )  # fmt: skip
    await asyncio.sleep(0.3)  # agents start up (groups, dead-man registration)
    try:
        yield fake
    finally:
        for a in (risk, exe, recon):
            a.stop()
        tasks[-1].cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await trade_c.aclose()
        await read_c.aclose()


async def cli(*argv: str) -> int:
    return await trade.run(trade.build_parser().parse_args(["--timeout", "10", *argv]))


async def test_place_modify_cancel_close(platform, capsys):
    fake = platform
    assert await cli("place", "BTCUSD", "buy", "2", "--limit", "49000") == 0
    [oid] = list(fake.orders)
    assert await cli("modify", "BTCUSD", str(oid), "--price", "49100") == 0
    assert fake.orders[oid]["limit_price"] == "49100"
    assert await cli("cancel", "BTCUSD", str(oid)) == 0
    assert fake.orders[oid]["state"] == "cancelled"

    assert await cli("place", "BTCUSD", "buy", "3", "--market") == 0
    assert fake.positions["BTCUSD"] == 3
    assert await cli("close", "BTCUSD") == 0
    assert fake.positions["BTCUSD"] == 0
    assert await cli("status") == 0
    out = capsys.readouterr().out
    assert "kill switch : off" in out and "agent execution" in out


async def test_double_submit_sends_one_order(platform):
    fake = platform
    codes = await asyncio.gather(
        *[
            cli("--key", "same-click", "place", "BTCUSD", "buy", "1", "--limit", "49000")
            for _ in range(3)
        ]
    )
    assert codes == [0, 0, 0]
    assert len(fake.placed()) == 1


async def test_over_limit_rejected_with_reason(platform, capsys):
    fake = platform
    assert await cli("place", "BTCUSD", "buy", "1000", "--limit", "49000") == 1
    out = capsys.readouterr().out
    assert "rejected" in out and "max_order_size" in out
    assert await cli("place", "BTCUSD", "buy", "1", "--limit", "60000") == 1  # fat finger
    assert "price_band" in capsys.readouterr().out
    assert not fake.placed()


async def test_kill_from_cli_flattens_and_blocks(platform, capsys):
    fake = platform
    fake.positions["ETHUSD"] = -4
    await cli("place", "BTCUSD", "buy", "1", "--limit", "49000")
    assert await cli("kill", "--reason", "drill") == 0
    for _ in range(50):
        if not fake.open_orders() and fake.positions.get("ETHUSD") == 0:
            break
        await asyncio.sleep(0.05)
    assert not fake.open_orders() and fake.positions["ETHUSD"] == 0
    assert await cli("place", "BTCUSD", "buy", "1", "--limit", "49000") == 1
    assert "kill_switch" in capsys.readouterr().out
    assert await cli("unkill") == 0
    assert await cli("place", "BTCUSD", "buy", "1", "--limit", "49000") == 0


async def test_deadman_cancels_when_execution_dies(platform):
    fake = platform
    assert await cli("place", "BTCUSD", "buy", "1", "--limit", "49000") == 0
    assert fake.heartbeat is not None
    # Simulate the connection being cut: the exchange stops receiving acks.
    fake.heartbeat["heartbeat_id"] = "someone-else"  # our acks now fail
    await asyncio.sleep(0.8)  # > TTL (600 ms)
    assert fake.check_heartbeat()
    assert not fake.open_orders()


async def test_external_order_shows_up(platform, pg_pool):
    fake = platform
    ext = fake.external_order("ETHUSD", "sell", 1, "3500")
    for _ in range(30):
        if await pg_pool.fetchval("SELECT origin FROM orders WHERE id = $1", ext["id"]):
            break
        await asyncio.sleep(0.1)
    assert await pg_pool.fetchval("SELECT origin FROM orders WHERE id = $1", ext["id"]) == (
        "external"
    )


async def test_guard_protects_position_opened_outside(platform, pg_pool, bus):
    """A position opened by hand on Delta, with no SL / TP, gets a position bracket through
    Risk -> Execution (Risk-page defaults: 0.5% stop, 1:2); once there, nothing more."""
    from engine.common.trading.guard import PositionGuard
    from engine.common.trading.limits import LimitStore

    fake = platform
    await LimitStore(pg_pool).set("default_stop_pct", "0.5", actor="t")
    fake.positions["BTCUSD"] = 5  # long 5 @ 50000, opened outside the app
    for _ in range(40):
        if await pg_pool.fetchval("SELECT size FROM positions WHERE symbol = 'BTCUSD'"):
            break
        await asyncio.sleep(0.1)
    guard = PositionGuard(pg_pool, bus, grace_s=30)
    assert await guard.check(now=1000) == []  # inside the grace period
    # "leave positions I open on Delta alone": nothing is added while that is on
    await LimitStore(pg_pool).set("leave_external_positions", True, actor="t")
    assert await PositionGuard(pg_pool, bus, grace_s=0).check(now=1031) == []
    await LimitStore(pg_pool).set("leave_external_positions", False, actor="t")
    (done,) = await guard.check(now=1031)
    assert done["stop_loss_price"] == "49750.00" and done["take_profit_price"] == "50500.00"
    for _ in range(50):
        if any(p == "/v2/orders/bracket" for _, p, _ in fake.calls):
            break
        await asyncio.sleep(0.1)
    (body,) = [b for _, p, b in fake.calls if p == "/v2/orders/bracket"]
    assert body["product_id"] == 84 and body["stop_loss_order"]["stop_price"] == "49750.00"
    assert body["take_profit_order"]["stop_price"] == "50500.00"
    for _ in range(50):  # the intent turns "done" just after the exchange call (slow CI)
        row = await pg_pool.fetchrow(
            "SELECT origin, status FROM order_intents WHERE action = 'set_position_bracket'"
        )
        if row and row["status"] == "done":
            break
        await asyncio.sleep(0.1)
    assert row["origin"] == "guard" and row["status"] == "done"
    for _ in range(40):  # reconciliation syncs the bracket orders
        n = await pg_pool.fetchval(
            "SELECT count(*) FROM orders WHERE symbol = 'BTCUSD'"
            " AND stop_order_type IS NOT NULL AND state = 'pending'"
        )
        if n == 2:
            break
        await asyncio.sleep(0.1)
    assert await guard.check(now=1031 + 301) == []  # protected now
    alerts = [d for _, k, d in await bus.read("alerts") if k == "guard.protect"]
    assert alerts and alerts[0]["severity"] == "critical"

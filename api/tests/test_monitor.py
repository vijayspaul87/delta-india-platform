"""Trade monitor: each event posted once per position; buttons go through Risk."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from api.tests.test_phase5_api import BTC, add_products
from engine.agents.setups.monitor import TradeMonitor
from engine.common import jsonx
from engine.common.trading.streams import ALERTS

URL = "/integrations/mattermost"


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={"mattermost_command_token": "tok"})


async def test_monitor_posts_once_and_buttons_work(api):
    pool, bus = api.pool, api.app.state.core.bus
    await add_products(pool, BTC)
    now = datetime.now(UTC)
    await pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, raw) VALUES ('BTCUSD', 100, 50000, '{}')"
    )
    await pool.execute(
        "INSERT INTO mark_prices (ts, symbol, price) VALUES ($1,'BTCUSD',50320)", now
    )
    rows = [
        (1, "sell", "market_order", "stop_loss_order", 49700, "pending", now),
        (2, "sell", "market_order", "take_profit_order", 50600, "pending", now),
        (3, "buy", "limit_order", None, 49000, "open", now - timedelta(minutes=30)),
    ]
    for oid, side, otype, stype, px, state, ts in rows:
        await pool.execute(
            "INSERT INTO orders (id, origin, symbol, side, order_type, stop_order_type,"
            " stop_price, limit_price, size, state, raw, created_at)"
            " VALUES ($1,'manual','BTCUSD',$2,$3,$4,$5,$6,100,$7,'{}',$8)",
            oid,
            side,
            otype,
            stype,
            px if stype else None,
            px if not stype else None,
            state,
            ts,
        )
    m = TradeMonitor(pool, bus, "http://api:8000/x", status_min=30)
    await m.check()
    await m.check()  # nothing new the second time
    got = [(k, d) for _, k, d in await bus.read(ALERTS)]
    kinds = [k for k, _ in got]
    assert kinds.count("watch.progress") == 1 and kinds.count("watch.status") == 1
    assert kinds.count("watch.order") == 1
    r1 = next(d for k, d in got if k == "watch.progress")
    assert "+1R" in r1["title"] and r1["mm_actions"][0]["name"] == "SL -> breakeven"
    # the buttons: breakeven (modify), cancel, close 50 % -> intents for Risk
    for k in ("watch.progress", "watch.order"):
        ctx = next(d for kk, d in got if kk == k)["mm_actions"][0]["integration"]["context"]
        r = await api.c.post(f"{URL}/action", json={"context": ctx, "user_name": "vijay"})
        assert r.status_code == 200
    acts = {r["action"]: r for r in await pool.fetch("SELECT action, params FROM order_intents")}
    assert set(acts) == {"modify", "cancel"}
    assert Decimal(jsonx.loads(acts["modify"]["params"])["stop_price"]) == 50000

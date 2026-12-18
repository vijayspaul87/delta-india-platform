"""SL -> breakeven button: checked when pressed (the stop's id now, the mark, the tick grid)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from api.routes.mattermost import breakeven_stop
from api.tests.test_phase5_api import BTC, add_products
from engine.common import jsonx
from engine.common.mmactions import action_key, sign
from engine.common.mmformat import alert_message

URL = "/integrations/mattermost"


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={"mattermost_command_token": "tok"})


def test_breakeven_stop_on_the_tick_grid_toward_profit() -> None:
    assert breakeven_stop(Decimal("45741.3"), False, Decimal("0.5")) == Decimal("45741.0")
    assert breakeven_stop(Decimal("45741.3"), True, Decimal("0.5")) == Decimal("45741.5")
    assert breakeven_stop(Decimal("45741"), True, None) == Decimal("45741")


def test_card_hides_title_and_button_data() -> None:
    body = 'symbol: BTCUSD\ntitle: X\nmm_actions: [{"id": "a"}]\npnl: 0.52'
    att = alert_message(
        "info", "watch.progress", "X", body, {"mm_actions": [{"id": "a"}], "pnl": "0.52"}
    )["attachments"][0]
    assert "mm_actions" not in att["text"] and "title:" not in att["text"]
    assert att["actions"] == [{"id": "a"}]
    assert [f["title"] for f in att["fields"]] == ["Symbol", "PnL"]  # P&L once, formatted


async def _setup(pool, mark: int, sl_ids: tuple[int, ...] = (7,)) -> None:
    await add_products(pool, BTC)
    now = datetime.now(UTC)
    # a short from 45741.3; its stop-loss was edited once (old id cancelled, a new one open)
    await pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, raw)"
        " VALUES ('BTCUSD', -100, 45741.3, '{}')"
    )
    await pool.execute("INSERT INTO mark_prices (ts, symbol, price) VALUES ($1,'BTCUSD',$2)",
                       now, mark)  # fmt: skip
    for i, oid in enumerate(sl_ids):
        await pool.execute(
            "INSERT INTO orders (id, origin, symbol, side, order_type, stop_order_type,"
            " stop_price, size, state, raw, created_at)"
            " VALUES ($1,'manual','BTCUSD','buy','market_order','stop_loss_order',46227.5,100,"
            "$2,'{}',$3)",
            oid,
            "pending" if i == len(sl_ids) - 1 else "cancelled",
            now,
        )


async def _press(api, order_id: int = 1) -> str:
    key = await action_key(api.app.state.core.bus)
    t = sign(key, {"a": "breakeven", "symbol": "BTCUSD", "order_id": order_id,
                   "price": "45741.3"}, 3600)  # fmt: skip
    r = await api.c.post(f"{URL}/action", json={"context": {"t": t}, "user_name": "vijay"})
    assert r.status_code == 200
    return str(r.json()["ephemeral_text"])


async def test_breakeven_uses_the_current_stop_and_the_tick(api):
    pool = api.pool
    await _setup(pool, mark=45200, sl_ids=(1, 7))
    await _press(api, order_id=1)  # the alert carried the old id
    row = await pool.fetchrow("SELECT params FROM order_intents WHERE action = 'modify'")
    p = jsonx.loads(row["params"])
    assert p["order_id"] == 7
    assert Decimal(p["stop_price"]) == Decimal("45741.0")


async def test_breakeven_refused_in_plain_words_when_price_is_back(api):
    pool = api.pool
    await _setup(pool, mark=45800)
    text = await _press(api)
    assert "trigger at once" in text
    assert await pool.fetchval("SELECT count(*) FROM order_intents") == 0


async def test_breakeven_without_position_or_stop(api):
    pool = api.pool
    await add_products(pool, BTC)
    assert "no open position" in await _press(api)


async def test_close_half_of_one_contract_is_refused(api):
    pool = api.pool
    await _setup(pool, mark=45200)
    await pool.execute("UPDATE positions SET size = -1")
    key = await action_key(api.app.state.core.bus)
    t = sign(key, {"a": "close", "symbol": "BTCUSD", "percent": 50}, 3600)
    r = await api.c.post(f"{URL}/action", json={"context": {"t": t}, "user_name": "vijay"})
    assert "whole position" in r.json()["ephemeral_text"]
    assert await pool.fetchval("SELECT count(*) FROM order_intents") == 0

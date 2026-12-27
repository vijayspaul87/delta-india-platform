"""Per-symbol SL / TP in points: suggestions from candles, step-up, delete; used by the
TradingView auto-bracket and Mattermost setups."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from api.tests.test_phase5_api import BTC, add_products
from engine.analysis.entry import load_setup
from engine.common.trading.brackets import bracket_prices, load_preset
from engine.common.trading.limits import LimitStore


def test_bracket_prices_preset() -> None:
    sl, tp = bracket_prices(
        "buy",
        Decimal(100_000),
        stop_pct=Decimal("0.5"),
        reward_risk=Decimal(2),
        preset=(Decimal(100), Decimal(300)),
    )
    assert (sl, tp) == (Decimal(99_900), Decimal(100_300))
    sl, tp = bracket_prices(
        "sell",
        Decimal(3_500),
        stop_pct=Decimal("0.5"),
        reward_risk=Decimal(2),
        preset=(Decimal(8), Decimal(20)),
    )
    assert (sl, tp) == (Decimal(3_508), Decimal(3_480))


async def test_presets_api(api):
    await add_products(api.pool, BTC)
    await api.create_user()
    await api.login()
    t0 = datetime.now(UTC) - timedelta(hours=20)
    await api.pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, source)"
        " VALUES ('BTCUSD','15m',$1,$2,$3,$4,$2,1,'t')",
        [
            (t0 + i * timedelta(minutes=15), 100_000 + i, 100_000 + i + 120, 100_000 + i - 80)
            for i in range(60)
        ],
    )
    r = (await api.req("GET", "/bracket-presets")).json()
    assert r["presets"] == []
    (sug,) = [s for s in r["suggestions"] if s["symbol"] == "BTCUSD"]
    assert 250 < float(sug["stop_points"]) < 350  # 1.5 x ~200 ATR
    await api.expire_stepup()
    body = {"stop_points": "100", "target_points": "300"}
    r = await api.req("PUT", "/bracket-presets/BTCUSD", json=body)
    assert r.status_code == 403
    await api.step_up()
    assert (await api.req("PUT", "/bracket-presets/NOPE", json=body)).status_code == 422
    assert (await api.req("PUT", "/bracket-presets/BTCUSD", json=body)).status_code == 200
    await LimitStore(api.pool).set("default_order_size", 1000, actor="t", scope="BTCUSD")
    got = (await api.req("GET", "/bracket-presets")).json()
    (p,) = got["presets"]
    assert p["symbol"] == "BTCUSD" and float(p["reward_risk"]) == 3.0
    # BTCUSD: 1 lot = 0.001 BTC -> $0.001 per point; 1000 lots = $1 per point
    (inst,) = [i for i in got["instruments"] if i["symbol"] == "BTCUSD"]
    assert float(inst["usd_per_point_per_lot"]) == 0.001
    assert int(inst["lots_for_usd_per_point"]) == 1000
    assert float(inst["usd_per_point_at_default"]) == 1.0
    assert inst["checked"] is None  # no open position to check it on
    # the smallest move needs more lots: $1 / (0.001 x tick)
    assert int(inst["lots_for_usd_per_tick"]) == round(1000 / float(inst["tick_size"]))
    assert float(p["usd_at_sl"]) == 100 and float(p["usd_at_tp"]) == 300
    assert await load_preset(api.pool, "BTCUSD") == (Decimal(100), Decimal(300))
    s, _ = await load_setup(api.pool, "BTCUSD")  # no 1m candles: no setup, but no error
    assert s.status == "no_trade"
    assert (await api.req("DELETE", "/bracket-presets/BTCUSD")).status_code == 200
    assert (await api.req("DELETE", "/bracket-presets/BTCUSD")).status_code == 404
    assert await load_preset(api.pool, "BTCUSD") is None

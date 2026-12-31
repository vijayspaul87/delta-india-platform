"""Chart timeframes built from stored candles, and saving strategy settings from the chart."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from api.routes.market import base_resolution, bucket_start
from api.tests.test_phase5_api import BTC, add_products, n
from engine.common import jsonx

DAY = datetime(2026, 12, 10, tzinfo=UTC)


async def add_candles(pool, resolution, start, count, step_min, *, mark=False):
    rows = []
    for i in range(count):
        ts = start + timedelta(minutes=i * step_min)
        p = Decimal(100 + i)
        rows.append(("BTCUSD", resolution, mark, ts, p, p + 2, p - 1, p + 1, Decimal(1), "ws"))
    await pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
        " source) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
        rows,
    )


@pytest.fixture
async def ready(api):
    await add_products(api.pool, BTC)
    await api.create_user()
    await api.login()
    return api


def test_base_resolution_and_buckets():
    stored = ["1m", "5m", "1h"]
    assert base_resolution("1m", stored) == "1m"
    assert base_resolution("7m", stored) == "1m"
    assert base_resolution("15m", stored) == "5m"
    assert base_resolution("4h", stored) == "1h"
    assert base_resolution("1d", stored) == "1h"
    assert base_resolution("7m", ["5m"]) is None
    assert base_resolution("6h", stored) is None  # not a chart timeframe
    # 7m bars restart at midnight UTC: the last bar of a day is 5 minutes long
    assert bucket_start(DAY + timedelta(minutes=1436), 7) == DAY + timedelta(minutes=1435)
    assert bucket_start(DAY + timedelta(days=1, minutes=3), 7) == DAY + timedelta(days=1)
    assert bucket_start(DAY + timedelta(hours=5, minutes=59), 240) == DAY + timedelta(hours=4)


async def test_app_config_lists_buildable_timeframes(ready):
    cfg = (await ready.c.get("/app-config")).json()
    assert cfg["resolutions"] == [
        "1m", "5m", "7m", "10m", "15m", "30m", "1h", "2h", "4h", "1d"
    ]  # fmt: skip
    assert cfg["stored_resolutions"] == ["1m", "5m", "1h"]


async def test_7m_bars_from_1m(ready):
    # 1m candles from 23:50 to 00:09 across midnight
    start = DAY - timedelta(minutes=10)
    await add_candles(ready.pool, "1m", start, 20, 1)
    bars = (await ready.c.get("/market/candles?symbol=BTCUSD&resolution=7m&limit=50")).json()
    times = [datetime.fromtimestamp(b["time"], UTC) for b in bars]
    # 23:48 (partial: data starts 23:50), 23:55 (5 min, day end), 00:00, 00:07
    assert times == [
        DAY - timedelta(minutes=12),
        DAY - timedelta(minutes=5),
        DAY,
        DAY + timedelta(minutes=7),
    ]
    first = bars[0]  # 1m candles i=0..4 (23:50..23:54)
    assert n(first["open"]) == 100 and n(first["close"]) == 105
    assert n(first["high"]) == 106 and n(first["low"]) == 99 and n(first["volume"]) == 5
    assert n(bars[2]["volume"]) == 7  # 00:00..00:06


async def test_limit_drops_a_cut_bar_and_before_pages(ready):
    await add_candles(ready.pool, "1m", DAY, 60, 1)
    bars = (await ready.c.get("/market/candles?symbol=BTCUSD&resolution=7m&limit=4")).json()
    # newest 4 bars: the first is complete, the last is still forming (minutes 56 to 59)
    assert len(bars) == 4 and [n(b["volume"]) for b in bars] == [7, 7, 7, 4]
    assert bars[-1]["time"] == int((DAY + timedelta(minutes=56)).timestamp())
    older = (
        await ready.c.get(
            f"/market/candles?symbol=BTCUSD&resolution=7m&limit=4&before={bars[0]['time']}"
        )
    ).json()
    assert older[-1]["time"] == bars[0]["time"] - 420 and len(older) == 4


async def test_daily_from_hourly_and_stored_passthrough(ready):
    await add_candles(ready.pool, "1h", DAY - timedelta(days=1), 48, 60)
    await add_candles(ready.pool, "1m", DAY, 3, 1)
    days = (await ready.c.get("/market/candles?symbol=BTCUSD&resolution=1d")).json()
    assert [b["time"] for b in days] == [
        int((DAY - timedelta(days=1)).timestamp()),
        int(DAY.timestamp()),
    ]
    assert n(days[0]["open"]) == 100 and n(days[0]["close"]) == 124
    one = (await ready.c.get("/market/candles?symbol=BTCUSD&resolution=1m")).json()
    assert len(one) == 3
    bad = await ready.c.get("/market/candles?symbol=BTCUSD&resolution=6h")
    assert bad.status_code == 422 and "7m" in bad.json()["detail"]["detail"]


async def test_strategy_params_saved_free_while_research(ready):
    api = ready
    await api.expire_stepup()
    p = {"length": 400, "bayes_thr": 0.5, "use_adx_gate": True, "marker_mode": "Important only"}
    r = await api.req("PUT", "/strategies/vj_bayes_ob/params", json={"params": p})
    assert r.status_code == 200, r.text
    assert r.json()["params"] == p and r.json()["state"] == "research"
    got = (await api.c.get("/strategies/vj_bayes_ob/state")).json()
    assert got["params"]["length"] == 400
    # once it trades, changes need step-up
    await api.pool.execute("UPDATE strategies SET state = 'paper' WHERE name = 'vj_bayes_ob'")
    r = await api.req("PUT", "/strategies/vj_bayes_ob/params", json={"params": {"length": 300}})
    assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    await api.step_up()
    r = await api.req("PUT", "/strategies/vj_bayes_ob/params", json={"params": {"length": 300}})
    assert r.json()["params"] == {"length": 300}
    audits = await api.pool.fetch(
        "SELECT action FROM audit_log WHERE action = 'api.strategy_params' ORDER BY id"
    )
    assert len(audits) == 2
    bad = await api.req("PUT", "/strategies/Bad Name/params", json={"params": {}})
    assert bad.status_code == 422
    nested = await api.req("PUT", "/strategies/x/params", json={"params": {"a": {"b": 1}}})
    assert nested.status_code == 422


async def test_known_strategies_are_registered_without_a_runner(ready):
    rows = (await ready.c.get("/strategies")).json()
    by = {r["name"]: r for r in rows}
    assert by["vj_bayes_ob"]["state"] == "research"
    # migration 0031: the runner strategies start in paper (simulated on a live server)
    two = {"ob_bands", "ob_zones_7m"}
    assert all(by[n]["state"] == "paper" and not by[n]["paused"] for n in two)
    assert {r["name"] for r in rows if r["has_runner"]} == two
    bands = by["ob_bands"]
    d = bands["schema"]["defaults"]
    assert (d["ltf_minutes"], d["trend_source"], d["setups"]) == (15, "htf", ["ob_retest"])
    # migration 0028: the saved settings carry the tuning too
    assert bands["params"]["strong_close"] is True and bands["params"]["trail_atr"] == 10
    assert all(by[n]["params"]["breakeven_r"] == 2 for n in ("ob_zones_7m", "ob_bands"))


async def test_mtf_settings_form_and_validation(ready):
    api = ready
    rows = (await api.c.get("/strategies")).json()
    mtf = next(r for r in rows if r["name"] == "ob_bands")
    keys = [f["key"] for f in mtf["schema"]["fields"]]
    assert keys[:5] == ["symbol", "risk_pct", "max_contracts", "htf_minutes", "ltf_minutes"]
    sym = next(f for f in mtf["schema"]["fields"] if f["key"] == "symbol")
    assert sym["options"] == ["BTCUSD"]  # TRADE_SYMBOLS: strategies trade BTC only
    d = mtf["schema"]["defaults"]
    assert (d["symbol"], d["risk_pct"], d["htf_minutes"], d["ltf_minutes"]) == (
        "BTCUSD",
        0.5,
        240,
        15,
    )
    assert next(r for r in rows if r["name"] == "vj_bayes_ob")["schema"] is None

    async def put(params):
        return await api.req("PUT", "/strategies/ob_bands/params", json={"params": params})

    ok = await put({"symbol": "BTCUSD", "risk_pct": 0.25, "htf_minutes": 60,
                    "setups": ["bos_retest", "pullback"]})  # fmt: skip
    assert ok.status_code == 200, ok.text
    assert ok.json()["params"]["setups"] == ["pullback", "bos_retest"]  # form order
    for bad, why in [
        ({"risk_pct": 5}, "between"),
        ({"symbol": "DOGEUSD"}, "one of"),
        ({"symbol": "ETHUSD"}, "one of"),
        ({"htf_minutes": 30}, "one of"),
        ({"setups": []}, "one or more"),
        ({"max_contracts": 1.5}, "whole number"),
        ({"surprise": 1}, "unknown setting"),
        ({"htf_ema_fast": 300, "htf_ema_slow": 200}, "shorter than slow"),
        ({"exit_on_htf_flip": "yes"}, "true or false"),
    ]:
        r = await put(bad)
        assert r.status_code == 422 and why in r.json()["detail"]["detail"], (bad, r.text)


async def test_runner_start_pause_and_one_strategy_per_symbol(ready):
    api = ready
    await api.pool.execute("UPDATE strategies SET state = 'backtested', paused = true")
    await api.expire_stepup()
    # starting (a trading state, unpaused) needs step-up; pausing never does
    start = {"state": "paper", "paused": False}
    r = await api.req("PUT", "/strategies/ob_bands/state", json=start)
    assert r.status_code == 403
    await api.step_up()
    r = await api.req("PUT", "/strategies/ob_bands/state", json=start)
    assert r.status_code == 200 and r.json()["state"] == "paper" and not r.json()["paused"]
    # both default to BTCUSD (TRADE_SYMBOLS): not two strategies on the same symbol
    r = await api.req(
        "PUT", "/strategies/ob_zones_7m/state", json={"state": "paper", "paused": False}
    )
    assert r.status_code == 409
    assert "ob_bands already trades BTCUSD" in r.json()["detail"]["detail"]
    await api.expire_stepup()
    r = await api.req("PUT", "/strategies/ob_bands/state", json={"paused": True})
    assert r.status_code == 200 and r.json()["paused"]
    rows = {x["name"]: x for x in (await api.c.get("/strategies")).json()}
    assert rows["ob_bands"]["has_runner"] and rows["ob_bands"]["run"] is None
    await api.pool.execute(
        "INSERT INTO strategy_events (name, kind, detail) VALUES ('ob_bands', 'entry', $1::jsonb)",
        '{"side": "buy"}',
    )
    ev = (await api.c.get("/strategies/ob_bands/events")).json()
    assert ev[0]["kind"] == "entry" and ev[0]["detail"] == {"side": "buy"}


async def test_order_book_snapshot(ready):
    api = ready
    empty = (await api.c.get("/market/book/BTCUSD")).json()
    assert empty == {"symbol": "BTCUSD", "ts": None, "bids": [], "asks": []}
    bids = [[str(50000 - i), str(i + 1)] for i in range(20)]
    asks = [[str(50001 + i), str(i + 1)] for i in range(20)]
    await api.pool.execute(
        "INSERT INTO orderbook_snapshots (ts, symbol, seq, bids, asks)"
        " VALUES (now(), 'BTCUSD', 1, $1::jsonb, $2::jsonb)",
        jsonx.dumps(bids).decode(),
        jsonx.dumps(asks).decode(),
    )
    b = (await api.c.get("/market/book/BTCUSD?depth=5")).json()
    assert b["bids"] == bids[:5] and b["asks"] == asks[:5] and b["ts"]


async def test_recent_trades_and_quote_day_stats(ready):
    api = ready
    assert (await api.c.get("/market/trades/BTCUSD")).json() == []
    await api.pool.execute(
        "INSERT INTO ticks (ts, symbol, price, size, buyer_role) VALUES"
        " (now() - interval '2 seconds', 'BTCUSD', 50000, 3, 'taker'),"
        " (now() - interval '1 second', 'BTCUSD', 49990, 2, 'maker'),"
        " (now() - interval '2 days', 'BTCUSD', 40000, 100, 'taker')"
    )
    t = (await api.c.get("/market/trades/BTCUSD?limit=2")).json()
    assert [(float(x["price"]), float(x["size"]), x["side"]) for x in t] == [
        (49990, 2, "sell"),
        (50000, 3, "buy"),
    ]
    await api.pool.execute(
        "INSERT INTO mark_prices (ts, symbol, price) VALUES"
        " (now() - interval '1 hour', 'BTCUSD', 51000),"
        " (now() - interval '2 hours', 'BTCUSD', 48000)"
    )
    q = (await api.c.get("/market/quote/BTCUSD")).json()
    assert float(q["volume_24h"]) == 5
    assert float(q["high_24h"]) >= 51000 and float(q["low_24h"]) <= 48000


async def test_two_paper_strategies_share_a_symbol_on_a_live_server(ready, monkeypatch):
    """On a live server Paper is simulated (no orders), so Trend zones and OB zones 7m can both
    paper-trade BTCUSD; two that send real orders on one symbol are still refused."""
    api = ready
    monkeypatch.setenv("DELTA_ENV", "production")
    await api.step_up()
    rows = {x["name"]: x for x in (await api.c.get("/strategies")).json()}
    assert "ob_zones_7m" in rows and rows["ob_zones_7m"]["has_runner"]
    paper = {"state": "paper", "paused": False}
    assert (await api.req("PUT", "/strategies/ob_bands/state", json=paper)).status_code == 200
    assert (await api.req("PUT", "/strategies/ob_zones_7m/state", json=paper)).status_code == 200
    live = {"state": "live_small", "paused": False}
    assert (await api.req("PUT", "/strategies/ob_bands/state", json=live)).status_code == 200
    r = await api.req("PUT", "/strategies/ob_zones_7m/state", json=live)
    assert r.status_code == 409 and "ob_bands already trades BTCUSD" in r.json()["detail"]["detail"]


async def test_built_bars_match_the_python_reference_and_are_quick(ready):
    """The database builds 7m bars exactly as aggregate() did (random 1m candles across days
    and a gap), and a 3 000-bar 7m request stays quick."""
    import random
    import time

    from api.routes.market import aggregate

    rnd = random.Random(7)  # noqa: S311 (test data)
    rows = []
    ts = DAY - timedelta(days=15)
    p = Decimal(45000)
    for i in range(21_500):
        if i == 9000:
            ts += timedelta(minutes=13)  # a gap in the data
        o = p
        p += Decimal(rnd.randint(-30, 30))
        hi, lo = max(o, p) + rnd.randint(0, 9), min(o, p) - rnd.randint(0, 9)
        rows.append(("BTCUSD", "1m", False, ts, o, hi, lo, p, Decimal(rnd.randint(1, 50)), "ws"))
        ts += timedelta(minutes=1)
    await ready.pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, volume,"
        " source) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)",
        rows,
    )
    t0 = time.perf_counter()
    resp = await ready.c.get(
        "/market/candles?symbol=BTCUSD&resolution=7m&limit=3000",
        headers={"Accept-Encoding": "gzip"},
    )
    took = time.perf_counter() - t0
    assert resp.headers["content-encoding"] == "gzip"  # ~6x smaller over the network
    got = resp.json()
    src = await ready.pool.fetch(
        "SELECT ts, open, high, low, close, volume FROM candles WHERE resolution = '1m'"
        " ORDER BY ts DESC LIMIT $1",
        3000 * 7 + 7,
    )
    want = aggregate(list(reversed(src)), 7)[1:][-3000:]
    assert len(got) == len(want) == 3000
    for g, w in zip(got, want, strict=True):
        assert g["time"] == w["time"]
        for k in ("open", "high", "low", "close", "volume"):
            assert n(g[k]) == w[k], (k, g, w)
    assert took < 2.0, took
    print(f"7m x 3000 built in {took * 1000:.0f} ms")


async def test_removing_the_stop_of_an_open_position_needs_step_up(ready):
    api = ready
    await api.pool.execute(
        "INSERT INTO positions (symbol, size, entry_price, raw) VALUES ('BTCUSD', 2, 50000, '{}')"
    )
    for oid, stop_type, stop in ((901, "stop_loss_order", 49000), (902, None, None)):
        await api.pool.execute(
            "INSERT INTO orders (id, origin, symbol, side, order_type, stop_order_type,"
            " stop_price, size, state, raw) VALUES"
            " ($1,'manual','BTCUSD','sell','limit_order',$2,$3,2,'open','{}')",
            oid, stop_type, stop,
        )  # fmt: skip
    await api.expire_stepup()
    # an ordinary order is cancelled freely; the stop (alone, or by cancel-all) is not
    r = await api.req("DELETE", "/orders/902?symbol=BTCUSD&wait_s=0")
    assert r.status_code != 403, r.text
    for path in ("/orders/901?symbol=BTCUSD&wait_s=0", "/orders?symbol=BTCUSD&wait_s=0"):
        r = await api.req("DELETE", path)
        assert r.status_code == 403 and r.json()["detail"]["error"] == "step_up_required"
    await api.step_up()
    r = await api.req("DELETE", "/orders/901?symbol=BTCUSD&wait_s=0")
    assert r.status_code != 403, r.text
    # no position: the same stop order is just an order
    await api.expire_stepup()
    await api.pool.execute("UPDATE positions SET size = 0")
    r = await api.req("DELETE", "/orders?symbol=BTCUSD&wait_s=0")
    assert r.status_code != 403, r.text


async def test_strong_signals_for_the_chart(api):
    """Entry, stop and exit of the STRONG and calm-month signals; WAIT when none is running."""
    assert (await api.c.get("/market/strong-signals")).status_code == 401
    await api.create_user()
    await api.login()
    empty = (await api.c.get("/market/strong-signals?symbol=xautusd")).json()
    assert (empty["now"], empty["running"], empty["signals"]) == ("WAIT", None, [])
    assert empty["month"]["calm"] is None and "not known yet" in empty["month_words"]
    await api.pool.execute(
        "INSERT INTO market_calls (source, alert_id, symbol, call, idea_side, entry, stop, target,"
        " agree, against, frames, confidence, exits) VALUES ('signal.strong', 's1', 'BTCUSD',"
        " 'SELL', 'sell', 50000, 50300, 5000, 0, 0, 0, 'high',"
        ' \'{"stop0": "50300", "atr": "200"}\')'
    )
    b = (await api.c.get("/market/strong-signals")).json()
    assert b["now"] == "SELL" and b["running"] == b["signals"][0]
    s = b["running"]
    assert (s["kind"], s["entry"], s["stop"], s["exit"]) == ("strong", 50000, 50300, None)
    assert (s["trail_from"], s["trail_points"]) == (49300, 1000)
    assert (await api.c.get("/market/strong-signals?days=0")).status_code == 422
    box = (await api.c.get("/market/trade-box?symbol=btcusd")).json()["box"]
    assert (box["kind"], box["side"], box["stop"], box["target"]) == ("strong", "sell", 50300, None)
    none = (await api.c.get("/market/trade-box?symbol=XAUTUSD")).json()
    assert none == {"symbol": "XAUTUSD", "box": None}


async def test_reversal_patterns_for_the_chart(api):
    """A double top out of stored 5m candles, on the timeframe asked for; closed candles only."""
    assert (await api.c.get("/market/patterns")).status_code == 401
    await api.create_user()
    await api.login()
    assert (await api.c.get("/market/patterns?resolution=9m")).status_code == 422
    assert (await api.c.get("/market/patterns?symbol=xautusd")).json()["patterns"] == []
    legs = [(100, 60), (130, 10), (115, 10), (130, 10), (108, 10)]
    px, at = [100.0], 100.0
    for to, steps in legs:
        px += [at + (to - at) * k / steps for k in range(1, steps + 1)]
        at = float(to)
    now = int(datetime.now(UTC).timestamp()) // 300 * 300
    rows = [(datetime.fromtimestamp(now - 300 * (len(px) - 1 - i), UTC),
             Decimal(str(px[max(i - 1, 0)])),
             Decimal(str(max(p, px[max(i - 1, 0)]) + 0.5)),
             Decimal(str(min(p, px[max(i - 1, 0)]) - 0.5)), Decimal(str(p)))
            for i, p in enumerate(px)]  # fmt: skip
    await api.pool.executemany(
        "INSERT INTO candles (symbol, resolution, ts, open, high, low, close, volume, is_mark,"
        " source) VALUES ('BTCUSD', '5m', $1, $2, $3, $4, $5, 1, false, 'ws')", rows)  # fmt: skip
    from engine.analysis import chartpatterns

    chartpatterns._CACHE.clear()
    d = (await api.c.get("/market/patterns?symbol=btcusd&resolution=5m")).json()
    (p,) = d["patterns"]
    assert (d["minutes"], p["kind"], p["side"], p["status"]) == (5, "double_top", "sell", "running")
    assert p["target"] < p["entry"] < p["level"] < p["stop"]
    assert p["record"]["n"] > 0


async def test_confirmation_test_settings(api):
    await api.create_user()
    await api.login()
    b = (await api.c.get("/market/confirm?symbol=btcusd")).json()
    assert b["settings"] == {"rsi": 60, "candles": 30} and b["watch"] is None
    ok = await api.req("PUT", "/market/confirm-settings", json={"rsi": 62.5, "candles": 60})
    assert ok.status_code == 200 and ok.json() == {"rsi": 62.5, "candles": 60}
    for bad in ({"rsi": 40, "candles": 30}, {"rsi": 60, "candles": 2}, {"rsi": 60}):
        assert (await api.req("PUT", "/market/confirm-settings", json=bad)).status_code == 422
    assert (await api.c.get("/market/confirm")).json()["settings"]["candles"] == 60

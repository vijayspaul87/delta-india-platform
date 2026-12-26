"""The worst-drop check (broken or only unlucky) and the shadow account (fixed rules)."""

from datetime import UTC, datetime, timedelta

from engine.analysis import worstdrop as W
from engine.common.trading import shadow as S
from engine.jarvis import tools as T
from engine.strategies.registry import KEPT


def test_worst_drop():
    assert W.worst([1, -1, -1, 2, -0.5]) == 2 and W.worst([1, 2]) == 0 and W.worst([]) == 0
    assert set(W.expected()) == set(KEPT)
    good = W.expected()["confluence_wide"]
    early = W.check("confluence_wide", [-1.0] * 9)
    assert early["verdict"] == "early" and early["drop"] == 9 and early["bad_drop"] > 5
    assert W.check("confluence_wide", good[:30])["verdict"] == "normal"
    c = W.check("confluence_wide", [-1.0] * 20)
    assert c["verdict"] == "broken" and "pause it" in W.line(c)
    assert W.check("mtf_trend", [1.0]) is None


def test_the_verdict_needs_trades_and_a_clear_difference():
    def rows(n, a, b):
        return [{"you": a[i % 2], **dict.fromkeys(S.NAMES, b[i % 2])} for i in range(n)]

    def said(r):
        return {x["verdict"] for x in S.summarise(r)["rules"]}

    assert said(rows(10, (0, 0), (5, 6))) == {"few"}
    assert said(rows(40, (0, 0), (5, 6))) == {"better"}
    assert said(rows(40, (0, 0), (-5, -6))) == {"worse"}
    assert said(rows(40, (0, 0), (9, -8))) == {"same"}


async def test_shadow_account(pg_pool, bus):
    now = datetime.now(UTC).replace(second=0, microsecond=0)
    t0 = now - timedelta(minutes=200)
    await pg_pool.execute(
        "INSERT INTO products (id, symbol, contract_type, state, tick_size, contract_value, raw)"
        " VALUES (84, 'BTCUSD', 'perpetual_futures', 'live', 0.5, 0.001, '{}')"
    )

    # flat at 50000; minute 20 falls to 49700 (past the 0.5 % stop, inside the wide one); then up
    # to 52500 and back to 50000 (the wide stop has followed: 52500 - 1000)
    def px(i):
        return 49_700 if i == 20 else 52_500 if i == 60 else 50_000

    await pg_pool.executemany(
        "INSERT INTO candles (symbol, resolution, is_mark, ts, open, high, low, close, source)"
        " VALUES ('BTCUSD','1m',false,$1,$2,$2,$2,$2,'t')",
        [(t0 + timedelta(minutes=i), float(px(i))) for i in range(-300, 201)],
    )
    # bought by hand, sold at the low; bought again 5 minutes after that loss, sold flat
    f = [("buy", 50_000, 0), ("sell", 49_700, 20), ("buy", 50_000, 25), ("sell", 50_000, 30)]
    await pg_pool.executemany(
        "INSERT INTO fills (fill_id, order_id, client_order_id, origin, side, size, price, role,"
        " ts, symbol) VALUES ($1,$2,NULL,'external',$3,100,$4::numeric,'taker',$5,'BTCUSD')",
        [(f"f{k}", k, s, str(p), t0 + timedelta(minutes=m)) for k, (s, p, m) in enumerate(f)],
    )
    s = await S.shadow(pg_pool, 30)
    r = {x["rule"]: x for x in s["rules"]}
    # 100 lots = 0.1 BTC; the fee is 0.05 % each way
    fee = 0.1 * 0.0005
    assert s["trades"] == 2 and s["net"] == round(-30 - fee * (99_700 + 100_000), 2)
    # the first is stopped at 49750, the second reaches its 1:2 target at 50500
    assert r["hands_off"]["net"] == round(-25 + 50 - fee * (99_750 + 100_500), 2)
    # both ride to the trailed 51500 with a quarter of the size
    assert r["wide"]["net"] == round(2 * (37.5 - fee / 4 * 101_500), 2)
    assert r["calm"]["skipped"] == 1 and r["calm"]["difference"] == round(fee * 100_000, 2)
    assert {x["verdict"] for x in s["rules"]} == {"few"}
    _, said, ok = await T.run_tool(T.Ctx(pg_pool, bus, None), "shadow_account", {})
    assert ok and "2 of the owner's own trades" in said and "too few trades to say" in said
    assert await pg_pool.fetchval("SELECT count(*) FROM order_intents") == 0


async def test_nothing_to_replay(pg_pool, bus):
    _, said, ok = await T.run_tool(T.Ctx(pg_pool, bus, None), "shadow_account", {"days": 5})
    assert ok and "No closed trades" in said

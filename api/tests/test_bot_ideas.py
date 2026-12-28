"""Bot -> Confluence tab: recent confluence ideas with their paper trade."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from engine.common import jsonx


async def _idea(
    pool, t: int, side: str, strong: bool, ago_h: float, kind: str = "signal.confluence"
) -> None:
    payload = {"id": f"BTCUSD:7:{t}", "symbol": "BTCUSD", "side": side, "score": 7, "max": 8,
               "strong": strong, "entry": 50000, "stop": 49700, "target_2r": 50600,
               "trend": "up"}  # fmt: skip
    await pool.execute(
        "INSERT INTO alert_log (ts, severity, kind, title, channels, payload)"
        " VALUES ($1, 'important', $3, 'x', '{}', $2::jsonb)",
        datetime.now(UTC) - timedelta(hours=ago_h),
        jsonx.dumps(payload).decode(),
        kind,
    )


async def test_confluence_ideas_with_paper_results(api):
    await api.create_user()
    await api.login()
    pool = api.pool
    now = datetime.now(UTC)
    await _idea(pool, 1000, "buy", True, 1)  # won in paper
    await _idea(pool, 2000, "sell", False, 0.5)  # paper strategy was off: no trade
    await _idea(pool, 3000, "buy", False, 24 * 40)  # too old
    await pool.execute(
        "INSERT INTO bot_trades (mode, strategy, symbol, side, size, entry, stop_loss,"
        " take_profit, risk_usd, setup_id, opened_at, filled_at, closed_at, result, pnl_usd)"
        " VALUES ('paper','confluence','BTCUSD','buy',1,50000,49700,50600,5,"
        " 'confluence:BTCUSD:1000',$1,$1,$1,'tp',10)",
        now,
    )
    res = await api.c.get("/bot/ideas?days=14")
    assert res.status_code == 200, res.text
    r = res.json()
    ideas = r["ideas"]
    assert [i["side"] for i in ideas] == ["sell", "buy"]  # newest first, old one left out
    assert ideas[0]["paper"] is None
    won = ideas[1]
    assert won["strong"] is True and won["score"] == 7
    assert won["paper"]["result"] == "tp" and won["paper"]["r"] == 2.0
    assert Decimal(str(won["paper"]["pnl_usd"])) == 10_000  # 1 lot, shown at 1,000
    assert set(r["strategies"]) == {"confluence_wide", "conviction_4h", "conviction_calm"}
    assert "not known yet" in r["months"]["BTCUSD"]  # no hourly history here
    assert {i["type"] for i in ideas} == {"confluence"}
    # a near miss shows with the rest, and alone with ?type=
    await _idea(pool, 4000, "sell", False, 0.2, kind="signal.near")
    every = (await api.c.get("/bot/ideas")).json()["ideas"]
    assert every[0]["type"] == "missed_near" and len(every) == 3
    near = (await api.c.get("/bot/ideas?type=missed_near")).json()["ideas"]
    assert [i["type"] for i in near] == ["missed_near"]


async def test_learning_board_and_turning_a_lesson_off(api):
    assert (await api.c.get("/bot/learning")).status_code == 401
    await api.create_user()
    await api.login()
    lid = await api.pool.fetchval(
        "INSERT INTO alert_lessons (title, rule, rule_key, status) VALUES"
        " ('Skip nights', '{\"mode\": \"skip\", \"hours_utc\": [2]}', 'k', 'on') RETURNING id"
    )
    r = (await api.c.get("/bot/learning")).json()
    assert r["kinds"] == [] and r["last"] is None
    assert [(x["title"], x["status"]) for x in r["lessons"]] == [("Skip nights", "on")]
    assert (await api.req("POST", f"/bot/learning/lessons/{lid}/off")).status_code == 200
    assert (await api.req("POST", f"/bot/learning/lessons/{lid}/off")).status_code == 409
    assert (await api.c.get("/bot/learning")).json()["lessons"][0]["status"] == "off"

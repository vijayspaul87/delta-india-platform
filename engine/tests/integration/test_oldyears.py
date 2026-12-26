"""The bots on 2020 to 2023: the stored result is complete, and says who is trading now."""

from engine.analysis import oldyears as O
from engine.jarvis import tools as T
from engine.strategies.registry import SCHEMAS


def test_the_file_and_the_verdicts():
    rows = O.record()["rows"]
    assert set(SCHEMAS) <= set(rows)
    for r in rows.values():
        assert list(r["years"]) == ["2020", "2021", "2022", "2023"]
        assert sum(n for n, _ in r["years"].values()) == r["trades"]
    y = {"2020": [60, -0.2], "2021": [60, -0.3]}
    assert O.verdict({"trades": 120, "avg_r": -0.25, "t": -3, "years": y}) == "loser"
    assert O.verdict({"trades": 80, "avg_r": -0.25, "t": -3, "years": y}) == "minus"  # too few
    up = y | {"2022": [9, 0.1]}
    assert O.verdict({"trades": 129, "avg_r": -0.2, "t": -3, "years": up}) == "minus"
    assert O.verdict({"trades": 129, "avg_r": 0.2, "t": 1, "years": up}) == "plus"


async def test_who_is_still_trading(pg_pool, bus):
    b = await O.board(pg_pool)
    rows = {r["strategy"]: r for r in b["rows"]}
    assert set(rows) >= set(SCHEMAS)
    assert not {"autopilot", "mtf_trend", "confluence", "smc_60m"} & set(rows)  # removed bots
    assert rows["ob_bands"]["on"] and not rows["ob_bands"]["live"]
    await pg_pool.execute("UPDATE strategies SET paused = true WHERE name = 'ob_bands'")
    await pg_pool.execute("UPDATE strategies SET state = 'live' WHERE name = 'ob_zones_7m'")
    rows = {r["strategy"]: r for r in (await O.board(pg_pool))["rows"]}
    assert not rows["ob_bands"]["on"] and rows["ob_zones_7m"]["live"]
    _, text, ok = await T.run_tool(T.Ctx(pg_pool, bus, None), "old_years", {})
    assert ok and "(ob_bands)" in text and "autopilot" not in text

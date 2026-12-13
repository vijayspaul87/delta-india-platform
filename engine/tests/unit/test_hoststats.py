"""Host figures and the Server page's alarm rules."""

from datetime import date

from engine.common import hoststats


def test_memory_and_disk() -> None:
    m = hoststats.memory("MemTotal:       8000000 kB\nMemAvailable:    600000 kB\n")
    assert m["total_gb"] == 8.2 and m["available_pct"] == 7.5
    d = hoststats.disk("/")
    assert d["total_gb"] > 0 and 0 <= d["used_pct"] <= 100


def test_alarms() -> None:
    ok_d = {"used_pct": 40.0, "free_gb": 50.0, "total_gb": 80.0}
    ok_m = {"total_gb": 8.0, "available_gb": 4.0, "available_pct": 50.0}
    ok_l = {"cpus": 4, "load5": 1.0}
    today = date(2026, 12, 13)
    assert hoststats.alarms(ok_d, ok_m, ok_l, date(2027, 6, 1), today) == []
    a = hoststats.alarms(
        {**ok_d, "used_pct": 90.0},
        {**ok_m, "available_pct": 5.0},
        {"cpus": 2, "load5": 4.0},
        date(2026, 12, 18),
        today,
    )
    levels = [x["level"] for x in a]
    assert levels == ["critical", "warning", "warning", "critical"]
    assert "renewal in 5 days" in a[-1]["text"]
    assert hoststats.alarms(ok_d, ok_m, ok_l, date(2027, 1, 2), today)[0]["level"] == "warning"

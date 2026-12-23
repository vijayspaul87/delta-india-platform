"""The duel alert: a closed trade of yours paired with the app's call is announced once."""

from datetime import UTC, datetime, timedelta

from engine.analysis import challenge
from engine.common.trading.streams import ALERTS


class _Bus:
    def __init__(self):
        self.sent = []

    async def publish_json(self, stream, kind, data):
        self.sent.append((stream, kind, data))


async def test_a_duel_is_announced_once(pg_pool, monkeypatch):
    t0 = datetime.now(UTC) - timedelta(hours=2)
    trip = {"symbol": "BTCUSD", "side": "long", "opened_at": t0, "r": 1.5, "closed_at": t0}

    async def fake_card(pool, days=7):
        return {"trades": [trip]}

    monkeypatch.setattr("engine.common.trading.mycard.my_card", fake_card)
    await pg_pool.execute(
        "INSERT INTO market_calls (source, alert_id, symbol, call, idea_side, entry, stop, target,"
        " agree, against, frames, confidence, why, title, outcome, created_at) VALUES"
        " ('signal.claude', 'duel-1', 'BTCUSD', 'BUY', 'buy', 100, 99, 102, 1, 0, 3, 'medium',"
        " '', 'test', 'stop', $1)",
        t0 + timedelta(minutes=5),
    )
    bus = _Bus()
    first = await challenge.duels(pg_pool, bus)
    again = await challenge.duels(pg_pool, bus)
    assert len(first) == 1 and again == []
    kinds = [k for s, k, _ in bus.sent if s == ALERTS]
    assert kinds == ["challenge.duel"]
    assert bus.sent[0][2]["winner"] == "you"

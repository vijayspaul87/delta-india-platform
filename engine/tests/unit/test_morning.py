"""The morning verdict's text: the duels, the totals, who is ahead and why, one decision."""

from datetime import UTC, datetime, timedelta

from engine.analysis import morning as M
from engine.analysis.challenge import Side
from engine.common.mmformat import alert_message

DAY = datetime(2026, 12, 23, 9, tzinfo=UTC)


def board(app, you, leader):
    return {"app": Side("app", *app), "you": Side("you", *you), "leader": leader,
            "unscored_trades": []}  # fmt: skip


APP_AHEAD = board((20, 10, 10.0, 0.5), (12, 3, -2.4, -0.2), "app")


def duel(winner, you, app, side="buy"):
    return {"symbol": "BTCUSD", "side": side, "you_r": you, "app_r": app, "winner": winner}


def test_text_has_duels_totals_leader_and_decision():
    t = M.text(DAY, [duel("you", 1.5, -1.0), duel("app", -1, 2, "sell")], APP_AHEAD, "Do X.")
    assert t.splitlines() == [
        "Yesterday's duels (23 Dec): you won 1, the app won 1, ties 0.",
        "- ✅ You won · BTCUSD BUY: you +1.50R, the app -1.0R",
        "- ❌ The app won · BTCUSD SELL: you -1.00R, the app +2.0R",
        "Last 30 days: the app +10.0R over 20 calls, you -2.4R over 12 trades"
        " (R before Delta's fees).",
        "Who is ahead: The app is ahead: +0.50R a trade against -0.20R for you, because more of"
        " the trades win (50% against 25%).",
        "For you to decide: Do X.",
    ]


def test_quiet_day_and_long_list():
    t = M.text(DAY, [], APP_AHEAD, "")
    assert "duels (23 Dec): none" in t and t.endswith("For you to decide: nothing today.")
    t = M.text(DAY, [duel("tie", 0, 0)] * (M.MAX_DUELS + 2), APP_AHEAD, "")
    assert t.count("🤝 Tie") == M.MAX_DUELS and "and 2 more" in t


def test_who_is_ahead_in_words():
    early = M.ahead(board((20, 10, 10.0, 0.5), (3, 1, 0.0, 0.0), "too early"))
    assert early.startswith("Too early to say") and "you have 3 graded trades" in early
    assert M.ahead(board((10, 4, 2, 0.2), (10, 5, 2, 0.2), "tie")).startswith("Level")
    # ahead with fewer wins: the size of the wins and losses, not the win rate
    you = M.ahead(board((10, 5, 1, 0.1), (10, 4, 6, 0.6), "you"))
    assert you.startswith("You are ahead: +0.60R") and "not more wins (40% against 50%)" in you


def test_at_most_one_decision_most_pressing_first():
    cards = [{"id": 8, "title": "Later", "expires_at": DAY + timedelta(days=2)},
             {"id": 7, "title": "Sooner", "expires_at": DAY}]  # fmt: skip
    switch = [{"task": "checkin", "from_model": "big", "to_model": "small"}]
    undone = {"id": 1, "can_undo": False, "evidence": {"title": "Old"}}
    change = {"id": 2, "can_undo": True, "evidence": {"title": "RR 2 to 3"}}
    assert "#7: Sooner" in M.decision(cards, switch, [change])
    assert "big was not available for checkin" in M.decision([], switch, [change])
    assert "paper change #2: RR 2 to 3" in M.decision([], [], [undone, change])
    assert M.decision([], [], [undone]) == ""


def test_yesterday_is_the_india_day():
    # 00:30 UTC = 06:00 IST on the 24th: yesterday runs 22 Dec 18:30 to 23 Dec 18:30 UTC
    a, b = M.yesterday(datetime(2026, 12, 24, 0, 30, tzinfo=UTC))
    assert (a, b) == (datetime(2026, 12, 22, 18, 30, tzinfo=UTC),
                      datetime(2026, 12, 23, 18, 30, tzinfo=UTC))  # fmt: skip
    # 20:00 UTC is already the next day in India
    assert M.yesterday(datetime(2026, 12, 23, 20, tzinfo=UTC)) == (a, b)


def test_card():
    att = alert_message("info", M.KIND, "Morning verdict · 24 Dec", "", {"note": "Line one"})
    att = att["attachments"][0]
    assert att["title"] == ":sunrise: Morning verdict · 24 Dec"
    assert att["text"].startswith("Line one") and "nothing was placed" in att["text"]

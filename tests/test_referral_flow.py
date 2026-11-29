"""Referral logic tests: attribution, confirmation, stats and admin helpers."""
from __future__ import annotations


def test_referral_flow(fresh_db):
    db = fresh_db
    db.create_user(1, "alice", "Alice", "CODE_A")
    db.create_user(2, "bob", "Bob", "CODE_B")

    assert db.get_user(1)["ref_code"] == "CODE_A"
    assert db.set_referrer(2, 1) is True
    # Attribution happens once only.
    assert db.set_referrer(2, 999) is False

    assert db.add_referral(1, 2) is True
    assert db.add_referral(1, 2) is False  # unique per invited user

    assert db.get_stats(1) == {"confirmed": 0, "pending": 1, "rank": None}
    assert db.confirm_referral(2) is True
    assert db.confirm_referral(2) is False

    stats = db.get_stats(1)
    assert stats["confirmed"] == 1
    assert stats["pending"] == 0
    assert stats["rank"] == 1

    rows = db.list_referrals(1)
    assert len(rows) == 1
    assert rows[0]["status"] == "confirmed"
    assert rows[0]["first_name"] == "Bob"


def test_confirmation_is_first_wins_and_ranked(fresh_db):
    db = fresh_db
    db.create_user(10, "a", "A", "C10")
    db.create_user(11, "b", "B", "C11")
    db.create_user(12, "c", "C", "C12")
    for invited, referrer in ((11, 10), (12, 10)):
        db.set_referrer(invited, referrer)
        db.add_referral(referrer, invited)
        db.confirm_referral(invited)

    top = db.get_top(5)
    assert top[0]["user_id"] == 10
    assert top[0]["cnt"] == 2


def test_daily_series_has_no_gaps(fresh_db):
    series = fresh_db.daily_confirmed(7)
    assert len(series) == 7
    assert all({"date", "count"} == set(row) for row in series)
    dates = [row["date"] for row in series]
    assert dates == sorted(dates)


def test_user_search_and_paging(fresh_db):
    db = fresh_db
    for index in range(12):
        db.create_user(
            50_000 + index, f"searchme{index}", f"Search {index}", f"SEARCH{index}"
        )
    page = db.list_users(query="searchme3", page=1, page_size=5)
    assert page["total"] == 1
    assert page["items"][0]["user_id"] == 50_003

    everything = db.list_users(query="SEARCH", page=2, page_size=5)
    assert everything["pages"] >= 3
    assert len(everything["items"]) == 5


def test_settings_roundtrip(fresh_db):
    db = fresh_db
    db.set_setting("channel_id", "@hello")
    assert db.get_setting("channel_id") == "@hello"
    db.set_setting("channel_id", "@bye")
    assert db.get_setting("channel_id") == "@bye"
    assert db.get_setting("missing", "fallback") == "fallback"

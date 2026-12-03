"""VPN reward rules: points, stock, anti-abuse caps and admin inventory."""
from __future__ import annotations

from app import database as db


def _member(fresh_db, user_id: int = 1, confirmed: int = 0):
    fresh_db.create_user(user_id, f"user{user_id}", f"User {user_id}", f"C{user_id}")
    for index in range(confirmed):
        invited = 900_000 + user_id * 100 + index
        fresh_db.create_user(invited, f"inv{invited}", "Invited", f"CI{invited}")
        fresh_db.set_referrer(invited, user_id)
        fresh_db.add_referral(user_id, invited)
        fresh_db.confirm_referral(invited)
    return user_id


def _stock(fresh_db, count: int = 3):
    return fresh_db.add_configs(
        [f"vless://uuid{index}@srv.example:443?type=ws#{index}" for index in range(count)]
    )


def test_points_gate_blocks_claim(fresh_db):
    db.set_setting("config_cost", "2")
    db.set_setting("config_trial", "0")
    user = _member(fresh_db, confirmed=1)
    _stock(fresh_db)

    state = db.reward_state(user)
    assert state["balance"] == 1 and state["cost"] == 2
    assert state["can_claim"] is False and state["reason"] == "insufficient"

    result = db.claim_config(user)
    assert result["ok"] is False
    assert result["remaining"] == 1
    assert db.stock_count() == 3  # nothing left the pool


def test_claim_delivers_exactly_one_config(fresh_db):
    db.set_setting("config_cost", "1")
    db.set_setting("config_trial", "0")
    db.set_setting("configs_per_day", "5")
    user = _member(fresh_db, confirmed=2)
    _stock(fresh_db)
    before = db.stock_count()

    first = db.claim_config(user)
    assert first["ok"] is True
    assert first["config"]["uri"].startswith("vless://")
    assert first["balance"] == 1
    assert db.stock_count() == before - 1

    second = db.claim_config(user)
    assert second["ok"] is True
    assert second["config"]["id"] != first["config"]["id"]
    assert db.stock_count() == before - 2

    third = db.claim_config(user)
    assert third["ok"] is False and third["reason"] == "insufficient"
    assert db.stock_count() == before - 2


def test_first_config_is_free_and_counts_as_trial(fresh_db):
    db.set_setting("config_cost", "4")
    _stock(fresh_db)
    user = _member(fresh_db, confirmed=0)

    state = db.reward_state(user)
    assert state["free"] is True and state["price"] == 0

    result = db.claim_config(user)
    assert result["ok"] is True and result["free"] is True and result["price"] == 0
    assert db.reward_state(user)["free"] is False


def test_daily_cap_stops_farming(fresh_db):
    db.set_setting("config_cost", "1")
    db.set_setting("config_trial", "0")
    db.set_setting("configs_per_day", "1")
    user = _member(fresh_db, confirmed=5)
    _stock(fresh_db, 5)

    assert db.claim_config(user)["ok"] is True
    blocked = db.claim_config(user)
    assert blocked["ok"] is False and blocked["reason"] == "daily_limit"
    assert db.reward_state(user)["used_today"] == 1


def test_empty_stock_queues_one_request_and_admin_fulfils(fresh_db):
    db.set_setting("config_cost", "1")
    db.set_setting("config_trial", "0")
    user = _member(fresh_db, confirmed=1)

    result = db.claim_config(user)
    assert result["ok"] is False and result["reason"] == "out_of_stock"
    assert db.claim_config(user)["queued"] is True  # repeated attempts stay one row
    waiting = db.waiting_requests()
    assert len(waiting) == 1 and waiting[0]["user_id"] == user

    _stock(fresh_db, 1)
    fulfilled = db.fulfill_request(waiting[0]["id"])
    assert fulfilled["ok"] is True
    assert db.waiting_requests() == []
    assert db.reward_state(user)["configs"][0]["kind"] == "vless"


def test_import_rejects_duplicates_and_junk(fresh_db):
    result = db.add_configs(
        [
            "vless://uid@srv.example:443#one",
            "vless://uid@srv.example:443#one",
            "not-a-config",
            "vmess://eyJhZGQiOiJob3N0In0=",
        ],
        points_cost=2,
        label="EU",
    )
    assert result == {"added": 2, "skipped": 1, "invalid": 1}
    assert db.stock_count() == 2
    assert db.add_configs(["vless://uid@srv.example:443#one"])["skipped"] == 1


def test_disabled_configs_never_ship_and_assigned_ones_stay(fresh_db):
    db.set_setting("config_cost", "0")
    db.set_setting("config_trial", "0")
    user = _member(fresh_db, confirmed=1)
    _stock(fresh_db, 2)
    first = db.list_configs("available")["items"][0]

    assert db.set_config_status(first["id"], "disable") is True
    handed = db.claim_config(user)
    assert handed["ok"] is True
    assert handed["config"]["id"] != first["id"]
    assert db.set_config_status(first["id"], "restore") is True
    assert db.delete_config(handed["config"]["id"]) is False
    assert db.delete_config(first["id"]) is True


def test_blocked_and_admin_listing(fresh_db):
    db.set_setting("config_cost", "0")
    db.set_setting("config_trial", "0")
    user = _member(fresh_db, confirmed=2)
    _stock(fresh_db, 2)

    assert db.set_blocked(user, True) is True
    assert db.claim_config(user)["reason"] == "blocked"
    assert db.set_blocked(user, False) is True
    assert db.claim_config(user)["ok"] is True

    listing = db.list_configs(status="assigned")
    assert listing["total"] == 1
    item = listing["items"][0]
    assert item["assigned_to"] == user
    assert "uri" not in item and item["uri_masked"].startswith("vless://")


def test_reward_api_requires_login_and_returns_state(client):
    client.headers.pop("X-Telegram-Init-Data", None)
    client.cookies.clear()
    assert client.get("/api/reward").status_code == 401


def test_reward_api_claim_flow(client, fresh_db):
    from tests.test_api import as_user

    db.set_setting("config_cost", "1")
    db.set_setting("config_trial", "0")
    _stock(fresh_db, 2)
    user = 777_001
    client = as_user(client, user)

    # The web app creates the member on first authenticated call.
    client.get("/api/me")
    fresh_db.register_referral(user)  # membership gate passed
    invited = 777_002
    fresh_db.create_user(invited, "invited", "Invited", "C777002")
    fresh_db.set_referrer(invited, user)
    fresh_db.add_referral(user, invited)
    fresh_db.confirm_referral(invited)

    state = client.get("/api/reward").json()
    assert state["can_claim"] is True and state["balance"] == 1

    claimed = client.post("/api/reward/claim").json()
    assert claimed["ok"] is True
    assert claimed["config"]["uri"].startswith("vless://")

    after = client.get("/api/reward").json()
    assert after["can_claim"] is False and after["reason"] == "daily_limit"
    assert len(after["configs"]) == 1


def test_admin_inventory_endpoints(client, fresh_db):
    from tests.test_api import TOKEN, as_user, init_data  # noqa: F401

    admin = as_user(client, 424242, "boss")
    imported = admin.post(
        "/api/admin/configs",
        json={"uris": "vless://a@srv:443#1\nvmess://eyJhZGQiOiJ4In0=\nbad", "label": "EU"},
    ).json()
    assert imported["added"] == 2 and imported["invalid"] == 1
    assert imported["stats"]["available"] == 2

    listing = admin.get("/api/admin/configs").json()
    assert listing["total"] == 2
    config_id = listing["items"][0]["id"]
    assert admin.post(f"/api/admin/configs/{config_id}/disable").status_code == 200
    assert admin.get("/api/admin/configs?status=disabled").json()["total"] == 1

    regular = as_user(client, 555_777, "plain")
    assert regular.get("/api/admin/configs").status_code == 403
    assert regular.post("/api/admin/configs", json={"uris": "vless://x@y#1"}).status_code == 403

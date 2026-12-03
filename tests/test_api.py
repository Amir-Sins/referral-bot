"""API tests: Telegram WebApp auth, dashboard payloads and admin access."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from app import config

TOKEN = config.BOT_TOKEN


def init_data(user: dict, auth_date: int | None = None) -> str:
    fields = {
        "auth_date": str(auth_date if auth_date is not None else int(time.time())),
        "query_id": "AAH-test",
        "user": json.dumps(user, separators=(",", ":")),
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def as_user(client, user_id: int, username: str = "tester"):
    client.headers["X-Telegram-Init-Data"] = init_data(
        {"id": user_id, "first_name": "تست", "username": username}
    )
    return client


def test_health_and_config(client):
    health = client.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["bot"] is True

    cfg = client.get("/api/config").json()
    assert "demo_mode" not in cfg
    assert cfg["bot_username"]


def test_demo_endpoints_are_gone(client):
    assert client.post("/api/demo/login", json={"role": "admin"}).status_code in (404, 405)
    assert client.post("/api/logout").status_code in (404, 405)


def test_security_headers_are_sent(client):
    response = client.get("/api/health")
    csp = response.headers["content-security-policy"]
    assert "frame-ancestors https://web.telegram.org" in csp
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"


def test_api_docs_are_off_by_default(client):
    assert client.get("/api/docs").status_code == 404
    assert client.get("/api/openapi.json").status_code == 404


def test_me_requires_auth(client):
    client.headers.pop("X-Telegram-Init-Data", None)
    assert client.get("/api/me").status_code == 401


def test_me_with_valid_init_data(client):
    client = as_user(client, 555001)
    payload = client.get("/api/me").json()

    assert payload["profile"]["user_id"] == 555001
    assert payload["invite_link"].endswith(payload["profile"]["ref_code"])
    assert payload["reward"]["threshold"] >= 1
    assert payload["stats"]["confirmed"] == 0
    assert payload["is_admin"] is False


def test_tampered_init_data_is_rejected(client):
    good = init_data({"id": 555002, "first_name": "x"})
    tampered = good.replace("first_name", "first_name_evil")
    client.headers["X-Telegram-Init-Data"] = tampered
    assert client.get("/api/me").status_code == 401


def test_expired_init_data_is_rejected(client):
    client.headers["X-Telegram-Init-Data"] = init_data(
        {"id": 555003, "first_name": "x"}, auth_date=int(time.time()) - 90_000
    )
    assert client.get("/api/me").status_code == 401


def test_admin_endpoints_are_guarded(client):
    client = as_user(client, 555010)
    assert client.get("/api/admin/overview").status_code == 403
    assert client.get("/api/admin/users").status_code == 403

    client = as_user(client, 424242, "boss")
    overview = client.get("/api/admin/overview")
    assert overview.status_code == 200
    body = overview.json()
    for key in ("total_users", "total_confirmed", "daily", "top", "channel"):
        assert key in body
    assert len(body["daily"]) == 14


def test_admin_can_update_settings(client):
    client = as_user(client, 424242, "boss")
    original = client.get("/api/admin/settings").json()

    updated = client.put(
        "/api/admin/settings",
        json={
            "channel_id": "@demo_channel",
            "channel_invite_link": "https://t.me/+demo",
            "reward_threshold": 7,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["channel_id"] == "@demo_channel"
    assert updated.json()["reward_threshold"] == 7

    me = client.get("/api/me").json()
    assert me["reward"]["threshold"] == 7
    assert me["channel"]["link"] == "https://t.me/+demo"

    client.put("/api/admin/settings", json={
        "channel_id": original["channel_id"],
        "channel_invite_link": original["channel_invite_link"],
        "reward_threshold": original["reward_threshold"],
    })


def test_admin_can_confirm_pending_referral(client):
    from app import database as db

    inviter = 777001
    invited = 777002
    db.create_user(inviter, "inviter", "دعوت‌کننده", "code-inviter")
    db.create_user(invited, "invited", "دعوت‌شده", "code-invited")
    db.set_referrer(invited, inviter)
    db.add_referral(inviter, invited)

    client = as_user(client, 424242, "boss")
    pending = client.get("/api/admin/pending").json()["items"]
    assert any(item["referred_id"] == invited for item in pending)

    confirmed = client.post(f"/api/admin/pending/{invited}/confirm")
    assert confirmed.status_code == 200
    assert db.get_stats(inviter)["confirmed"] == 1

    # A second confirm is a 404, not a double count.
    assert client.post(f"/api/admin/pending/{invited}/confirm").status_code == 404


def test_leaderboard_and_referrals(client):
    inviter = 888001
    client = as_user(client, inviter, "leader")
    client.get("/api/me")
    from app import database as db

    for index, status in enumerate(["confirmed", "confirmed", "pending"]):
        invited = 888100 + index
        db.create_user(invited, f"u{index}", f"کاربر {index}", f"code-{invited}")
        db.set_referrer(invited, inviter)
        db.add_referral(inviter, invited)
        if status == "confirmed":
            db.confirm_referral(invited)

    board = client.get("/api/leaderboard?limit=30").json()["items"]
    assert all({"rank", "name", "count"} <= set(row) for row in board)
    assert any(row["is_me"] for row in board)

    confirmed_only = client.get("/api/referrals?status=confirmed").json()
    assert len(confirmed_only["items"]) == 2
    assert all(item["status"] == "confirmed" for item in confirmed_only["items"])


def test_qr_svg(client):
    client = as_user(client, 555001)
    response = client.get("/api/qr.svg?code=demo-me")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert b"<svg" in response.content


def test_session_reports_telegram_only(client):
    fresh = client
    fresh.headers.pop("X-Telegram-Init-Data", None)
    assert fresh.get("/api/session").json() == {"authenticated": False}

    fresh = as_user(fresh, 555020)
    assert fresh.get("/api/session").json() == {"authenticated": True}


def test_cookie_session_is_not_accepted(client):
    """A forged cookie must never authenticate anyone."""
    fresh = client
    fresh.headers.pop("X-Telegram-Init-Data", None)
    fresh.cookies.set("refapp_session", "user_id=424242")
    assert fresh.get("/api/me").status_code == 401


def test_claim_is_rate_limited(client, fresh_db):
    from tests.test_api import init_data as make_init
    from app import database as db

    db.create_user(456_001, "spam", "Spam", "C456001")
    db.register_referral(456_001)  # membership gate passed

    headers = {
        "X-Telegram-Init-Data": make_init({"id": 456_001, "first_name": "spam"})
    }
    client.cookies.clear()
    statuses = [
        client.post("/api/reward/claim", headers=headers).status_code
        for _ in range(21)
    ]
    assert statuses[0] == 200
    assert statuses[-1] == 429


def test_spa_shell_is_served(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "داشبورد دعوت" in page.text


def test_spa_shell_never_renders_blank(client):
    """A missing stylesheet or script must not leave an empty white page."""
    text = client.get("/").text
    assert "<style>" in text
    assert "#0b0f1a" in text
    assert "در حال بارگذاری" in text
    assert client.get("/styles.css").status_code == 200
    assert client.get("/app.js").status_code == 200


# Telegram clients since Bot API 8 send a ``signature`` field. It is part of
# the HMAC data-check-string, so verification must not strip it.

def telegram_init_data(user: dict, *, signature: str = "Ab+Cd/ef==", auth_date: int | None = None,
                       encode_plus: bool = True) -> str:
    fields = {
        "query_id": "AAH-real-looking",
        "user": json.dumps(user, separators=(",", ":"), ensure_ascii=False),
        "auth_date": str(auth_date if auth_date is not None else int(time.time())),
        "chat_instance": "1234567890123456789",
        "chat_type": "private",
        "allows_write_to_pm": "true",
        "signature": signature,
    }
    check_string = "\n".join(f"{key}={value}" for key, value in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    data = urlencode(fields)
    if not encode_plus:
        # Some clients put the Base64 "+" of the signature in unencoded.
        data = data.replace("signature=Ab%2BCd%2Fef%3D%3D", "signature=Ab+Cd/ef==")
    return data


def test_me_accepts_current_telegram_init_data_with_signature(client):
    client.headers["X-Telegram-Init-Data"] = telegram_init_data(
        {"id": 555100, "first_name": "امضا", "username": "sig_user"}
    )
    response = client.get("/api/me")
    assert response.status_code == 200
    assert response.json()["profile"]["user_id"] == 555100


def test_me_accepts_unencoded_plus_in_signature(client):
    client.headers["X-Telegram-Init-Data"] = telegram_init_data(
        {"id": 555101, "first_name": "پلاس", "username": "plus_user"}, encode_plus=False
    )
    assert client.get("/api/me").status_code == 200


def test_tampered_signature_is_rejected(client):
    good = telegram_init_data({"id": 555102, "first_name": "x", "username": "tamper"})
    tampered = good.replace("signature=Ab", "signature=Zz")
    client.headers["X-Telegram-Init-Data"] = tampered
    assert client.get("/api/me").status_code == 401

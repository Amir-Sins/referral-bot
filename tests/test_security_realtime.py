"""Security tokens, signed requests, event bus and group lifecycle handlers."""
from __future__ import annotations

import asyncio

from app import database as db, handlers, realtime, security, services
from tests.test_membership import FakeCallbackUpdate


class User:
    def __init__(self, user_id, status_override=None):
        self.id = user_id
        self.username = f"u{user_id}"
        self.first_name = f"User {user_id}"
        self.is_bot = False
        self.status_override = status_override


class Chat:
    def __init__(self, chat_id, chat_type="group"):
        self.id = chat_id
        self.type = chat_type


class Member:
    def __init__(self, status):
        self.status = status


class Bot:
    username = "test_bot"

    def __init__(self, statuses=None):
        self.statuses = statuses or {}
        self.messages = []
        self.edits = []

    async def send_message(self, chat_id, text, **kwargs):
        self.messages.append((chat_id, text, kwargs))
        return type("Sent", (), {"message_id": 700 + len(self.messages)})()

    async def edit_message_text(self, chat_id, message_id, text, **kwargs):
        self.edits.append((chat_id, message_id, text, kwargs))

    async def edit_message_reply_markup(self, chat_id, message_id, **kwargs):
        self.edits.append((chat_id, message_id, "MARKUP", kwargs))

    async def get_chat_member(self, chat_id, user_id):
        status = self.statuses.get(user_id, "member")
        return Member(status)


class Ctx:
    def __init__(self, bot, args=None):
        self.bot = bot
        self.args = args or []


class MyChatUpdate:
    def __init__(self, chat, user, old, new):
        member = type(
            "ChatMember", (),
            {"status": new, "can_invite_users": True, "can_send_messages": True},
        )()
        self.my_chat_member = type(
            "Info", (),
            {"chat": chat, "from_user": user,
             "old_chat_member": type("Old", (), {"status": old})(),
             "new_chat_member": member},
        )()


class NewMembersUpdate:
    def __init__(self, chat, members):
        outer = self
        self.replies = []

        class Msg:
            def __init__(self):
                self.chat = chat
                self.new_chat_members = members

            async def reply_text(self, text, **kwargs):
                outer.replies.append((text, kwargs))
                return type("Sent", (), {"message_id": 800 + len(outer.replies)})()

        self.message = Msg()


def test_signed_token_valid_tampered_and_replay(fresh_db):
    token = security.mint_token(123, purpose="sse")
    claims = security.verify_token(token)
    assert claims and claims["uid"] == 123
    assert security.verify_token(token) is None  # nonce already used (replay)

    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    assert security.verify_token(tampered) is None
    assert security.verify_token(security.mint_token(123, purpose="other")) is None


def test_signed_request_valid_tampered_and_replay(fresh_db):
    headers = security.sign_request("POST", "/api/internal/events", b'{"a":1}')
    signature = headers["X-Signature"]
    assert security.verify_signature("POST", "/api/internal/events", b'{"a":1}', signature)
    assert not security.verify_signature("POST", "/api/internal/events", b'{"a":2}', signature)
    assert not security.verify_signature("POST", "/api/internal/events", b'{"a":1}', signature)


def test_event_bus_is_ordered_and_replay_safe(fresh_db):
    first = realtime.publish("membership_verified", {"user_id": 1})
    second = realtime.publish("referral_confirmed", {"user_id": 2}, source="web")
    events = db.fetch_events(since_id=first - 1)
    assert [row["id"] for row in events] == [first, second]
    assert events[0]["event_type"] == "membership_verified"
    pending = db.fetch_unprocessed_events("web")
    assert [row["id"] for row in pending] == [second]
    assert db.mark_event_processed(second)
    assert db.fetch_unprocessed_events("web") == []


def test_webhook_validates_secret_before_publishing(client, fresh_db):
    from app.web.api import _webhook_secret

    secret = _webhook_secret()
    payload = {"update_id": 9001, "message": {"message_id": 1}}
    assert client.post("/api/telegram/webhook/wrong", json=payload).status_code == 401
    response = client.post(
        f"/api/telegram/webhook/{secret}", json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": secret},
    )
    assert response.status_code == 200
    assert any(
        row["event_type"] == "telegram_update" for row in db.fetch_events()
    )
    assert client.post(f"/api/telegram/webhook/{secret}", json={"bad": 1}).status_code == 400


def test_duplicate_webhook_update_changes_nothing(client, fresh_db):
    from app.web.api import _webhook_secret

    secret = _webhook_secret()
    payload = {"update_id": 987654, "message": {"message_id": 1}}
    assert client.post(f"/api/telegram/webhook/{secret}", json=payload).status_code == 200
    before = len(db.fetch_events())
    response = client.post(f"/api/telegram/webhook/{secret}", json=payload)
    assert response.json().get("duplicate") is True
    assert len(db.fetch_events()) == before


def test_self_referral_and_blocked_referrer_are_rejected(fresh_db):
    db.create_user(1, "a", "A", "REF1")
    db.create_user(2, "b", "B", "REF2")
    assert services.set_pending_referrer(1, "REF1") is False  # self
    db.set_blocked(1, True)
    assert services.set_pending_referrer(2, "REF1") is False  # blocked


def test_referral_loop_is_rejected(fresh_db):
    for uid in (1, 2, 3):
        db.create_user(uid, f"u{uid}", f"U{uid}", f"REF{uid}")
    db.set_referrer(2, 1)
    db.set_referrer(3, 2)
    db.set_pending_referrer(1, 3)  # 3 -> 2 -> 1 is a loop
    result = services.confirm_membership(1, [("@x", True)])
    assert result["referrer"] is None
    assert db.get_referral(1) is None


def test_internal_events_requires_hmac_and_rejects_replay(client, fresh_db):
    body = b'{"event_type":"settings_updated","payload":{},"source":"web"}'
    headers = security.sign_request("POST", "/api/internal/events", body)
    assert client.post("/api/internal/events", content=body, headers=headers).status_code == 200
    assert client.post("/api/internal/events", content=body, headers=headers).status_code == 401
    assert client.post("/api/internal/events", content=body).status_code == 401


def test_realtime_token_needs_telegram_init_data(client, fresh_db):
    from tests.test_api import as_user

    client.headers.pop("X-Telegram-Init-Data", None)
    assert client.get("/api/realtime/token").status_code == 401
    as_user(client, 800001)
    token = client.get("/api/realtime/token").json()["token"]
    assert security.verify_token(token)["uid"] == 800001
    assert security.verify_token(token) is None  # one-time nonce


def test_bot_added_shows_manage_button_then_promotion_edits_same_message(fresh_db):
    owner = User(5001)
    chat = Chat(-1005001)
    bot = Bot({5001: "creator"})
    ctx = Ctx(bot)

    asyncio.run(handlers.my_chat_member(MyChatUpdate(chat, owner, "left", "member"), ctx))
    assert bot.messages[0][1] == handlers.BOT_ADDED_TEXT
    markup = bot.messages[0][2]["reply_markup"]
    button = markup.inline_keyboard[0][0]
    assert button.text == "ربات را مدیر کنید"
    assert button.callback_data == "admin_grant:-1005001"
    assert button.url is None

    placed = db.get_placement(chat.id)
    assert placed and placed["adder_is_owner"] == 1 and placed["message_id"]
    assert placed["can_invite_users"] == 1 and placed["can_send_messages"] == 1

    asyncio.run(handlers.my_chat_member(MyChatUpdate(chat, owner, "member", "administrator"), ctx))
    assert bot.edits
    assert bot.edits[0][1] == placed["message_id"]
    assert bot.edits[0][2] == handlers.BOT_ADMIN_TEXT
    assert "reply_markup" not in bot.edits[0][3]  # button completely removed
    assert db.get_placement(chat.id)["promoted"] == 1


class GrantQuery:
    def __init__(self, user_id, data):
        self.from_user = User(user_id)
        self.data = data
        self.message = type("Msg", (), {"chat_id": 99, "message_id": 700})()
        self.answers = []
        self.edits = []

    async def answer(self, *args, **kwargs):
        self.answers.append((args, kwargs))

    async def edit_message_reply_markup(self, **kwargs):
        self.edits.append(kwargs)


def test_owner_grant_button_opens_telegram_window(fresh_db):
    chat = Chat(-1009001)
    db.record_placement(chat.id, chat.type, 1, True, 700, chat_username="mychat")
    bot = Bot({1: "creator"})
    query = GrantQuery(1, f"admin_grant:{chat.id}")
    asyncio.run(handlers.admin_grant_callback(FakeCallbackUpdate(query), Ctx(bot)))
    assert query.answers and query.answers[0][1].get("show_alert") is True
    assert bot.messages
    markup = bot.messages[-1][2]["reply_markup"]
    url = markup.inline_keyboard[0][0].url
    assert url.startswith("https://t.me/test_bot?startgroup&admin=")
    assert "delete_messages" in url and "invite_users" in url


def test_owner_grant_link_for_channel_requests_channel_admin(fresh_db):
    chat = Chat(-1009003, "channel")
    db.record_placement(chat.id, chat.type, 1, True, 700)
    bot = Bot({1: "creator"})
    query = GrantQuery(1, f"admin_grant:{chat.id}")
    asyncio.run(handlers.admin_grant_callback(FakeCallbackUpdate(query), Ctx(bot)))
    url = bot.messages[-1][2]["reply_markup"].inline_keyboard[0][0].url
    assert url.startswith("https://t.me/test_bot?startchannel&admin=")
    assert "post_messages" in url


def test_non_owner_grant_button_turns_yellow(fresh_db):
    chat = Chat(-1009002)
    db.record_placement(chat.id, chat.type, 1, True, 700)
    bot = Bot({2: "member"})
    query = GrantQuery(2, f"admin_grant:{chat.id}")
    asyncio.run(handlers.admin_grant_callback(FakeCallbackUpdate(query), Ctx(bot)))
    assert query.edits
    button = query.edits[0]["reply_markup"].inline_keyboard[0][0]
    assert "شما مالک نیستید" in button.text
    assert "🟡" in button.text  # Bot API has no yellow style
    assert not bot.messages  # no Telegram window for a non-owner


def test_new_member_uses_owner_ref_link_and_is_deduplicated(fresh_db):
    owner = User(6001)
    chat = Chat(-1006001)
    bot = Bot({6001: "creator"})
    db.create_user(owner.id, owner.username, owner.first_name, "OWNERCODE")
    db.record_placement(chat.id, chat.type, owner.id, True, 1)

    newcomer = User(6002)
    update = NewMembersUpdate(chat, [newcomer])
    asyncio.run(handlers.new_chat_members(update, Ctx(bot)))
    assert len(update.replies) == 1
    text, kwargs = update.replies[0]
    assert "خوش آمدید" in text and "درباره ربات" in text
    url = kwargs["reply_markup"].inline_keyboard[0][0].url
    assert url == "https://t.me/test_bot?start=ref_OWNERCODE"
    assert db.get_user(newcomer.id)["pending_referrer_id"] == owner.id

    # The same join update delivered twice must not send two welcomes.
    again = NewMembersUpdate(chat, [newcomer])
    asyncio.run(handlers.new_chat_members(again, Ctx(bot)))
    assert again.replies == []


class OwnerChangeUpdate:
    def __init__(self, chat, user, old, new):
        self.chat_member = type(
            "Info", (),
            {"chat": chat, "from_user": user,
             "old_chat_member": type("Old", (), {"status": old})(),
             "new_chat_member": type("New", (), {"status": new})()},
        )()


def test_owner_change_updates_chat_referral(fresh_db):
    chat = Chat(-1008001)
    db.record_placement(chat.id, chat.type, 1, True, 1, owner_ref_code="OLDCODE")
    new_owner = User(8002)
    asyncio.run(
        handlers.owner_changed(
            OwnerChangeUpdate(chat, new_owner, "member", "creator"), Ctx(Bot())
        )
    )
    placed = db.get_placement(chat.id)
    assert placed["owner_telegram_id"] == new_owner.id
    assert placed["referral_code_owner"] == db.get_user(new_owner.id)["ref_code"]
    assert placed["referral_code_owner"] != "OLDCODE"


def test_new_member_without_owner_uses_plain_bot_link(fresh_db):
    adder = User(7001)
    chat = Chat(-1007001)
    db.record_placement(chat.id, chat.type, adder.id, False, 1)
    newcomer = User(7002)
    update = NewMembersUpdate(chat, [newcomer])
    asyncio.run(handlers.new_chat_members(update, Ctx(Bot())))
    url = update.replies[0][1]["reply_markup"].inline_keyboard[0][0].url
    assert url == "https://t.me/test_bot"

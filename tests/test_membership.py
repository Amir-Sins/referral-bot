"""Membership gate, channel configuration and first-verification referrals."""
from __future__ import annotations

import json

from telegram.constants import KeyboardButtonStyle

from app import config, database as db, membership as mm, settings

CHANNELS = [
    {"chat_id": "@one", "name": "چنل اول", "invite_link": "https://t.me/one", "position": 0},
    {"chat_id": "@two", "name": "چنل دوم", "invite_link": "https://t.me/two", "position": 1},
]


def test_channels_from_env_and_legacy_fallback(monkeypatch):
    monkeypatch.setenv(
        "CHANNELS_JSON",
        json.dumps([
            {"chat_id": "@a", "name": "A", "invite": "https://t.me/a"},
            {"chat_id": "-100123", "name": "B"},
        ]),
    )
    parsed = config._parse_channels()
    assert [item["chat_id"] for item in parsed] == ["@a", "-100123"]
    assert parsed[0]["name"] == "A"
    assert parsed[0]["invite_link"] == "https://t.me/a"

    monkeypatch.delenv("CHANNELS_JSON", raising=False)
    monkeypatch.setenv("CHANNEL_ID", "@legacy")
    monkeypatch.setenv("CHANNEL_INVITE_LINK", "https://t.me/legacy")
    parsed = config._parse_channels()
    assert len(parsed) == 1 and parsed[0]["chat_id"] == "@legacy"


def test_malformed_channels_json_still_builds_the_glass_button(monkeypatch):
    monkeypatch.setenv(
        "CHANNELS_JSON",
        "CHANNELS_JSON='[{\"chat_id\":\"@vpnconnectteam\",\"name\":\"VPN چنل\","
        "\"invite_link\":\"https://t.me/vpnconnectteam\"}]'",
    )
    parsed = config._parse_channels()
    assert len(parsed) == 1
    assert parsed[0]["chat_id"] == "@vpnconnectteam"
    markup = mm.gate_keyboard(parsed)
    first = markup.inline_keyboard[0][0]
    assert first.url == "https://t.me/vpnconnectteam"
    assert "VPN چنل" in first.text
    assert markup.inline_keyboard[-1][0].style == KeyboardButtonStyle.SUCCESS


def test_gate_keyboard_has_green_confirm_below_channel_buttons(monkeypatch):
    monkeypatch.setattr(mm, "channels", lambda: CHANNELS)
    markup = mm.gate_keyboard()
    rows = markup.inline_keyboard
    assert len(rows) == 3
    assert rows[0][0].url == "https://t.me/one" and "چنل اول" in rows[0][0].text
    assert rows[1][0].url == "https://t.me/two"
    confirm = rows[2][0]
    assert confirm.callback_data == mm.CONFIRM_CALLBACK
    assert confirm.style == KeyboardButtonStyle.SUCCESS

    error = mm.gate_keyboard(error=True).inline_keyboard[-1][0]
    assert error.style == KeyboardButtonStyle.DANGER
    assert "عضو همه" in error.text


def test_welcome_keyboard_has_three_glass_buttons(monkeypatch):
    monkeypatch.setattr(config, "WEBAPP_URL", "https://app.example.com")
    buttons = [b for row in mm.welcome_keyboard("my_bot", "CODE").inline_keyboard for b in row]
    assert len(buttons) == 3
    assert "startgroup=true" in buttons[0].url
    assert buttons[1].web_app.url == "https://app.example.com/?code=CODE"
    assert buttons[2].callback_data == mm.HELP_CALLBACK


class FakeMember:
    def __init__(self, status, is_member=False):
        self.status = status
        self.is_member = is_member


class FakeBot:
    def __init__(self, statuses):
        self.statuses = statuses

    async def get_chat_member(self, chat_id, user_id):
        return FakeMember(*self.statuses[chat_id])


def test_check_with_bot_requires_every_channel():
    import asyncio

    bot = FakeBot({"@one": ("member",), "@two": ("left",)})
    joined, details = asyncio.run(mm.check_with_bot(bot, CHANNELS, 42))
    assert joined is False
    assert [row["joined"] for row in details] == [True, False]

    bot = FakeBot({"@one": ("administrator",), "@two": ("restricted", True)})
    joined, _ = asyncio.run(mm.check_with_bot(bot, CHANNELS, 42))
    assert joined is True


def test_referral_counts_only_on_first_verification(fresh_db):
    fresh_db.create_user(1, "inviter", "Inviter", "C1")
    fresh_db.create_user(2, "invited", "Invited", "C2")
    fresh_db.create_user(3, "other", "Other", "C3")

    fresh_db.set_pending_referrer(2, 1)
    result = fresh_db.register_referral(2)
    assert result["referrer"]["user_id"] == 1
    assert result["referred_name"] == "@invited"
    assert fresh_db.get_referral(2)["status"] == "confirmed"
    assert fresh_db.is_verified(2) is True

    # A second signup, now through somebody else's link, must not count.
    fresh_db.set_pending_referrer(2, 3)
    assert fresh_db.register_referral(2) is None
    assert fresh_db.get_stats(3)["confirmed"] == 0
    assert fresh_db.get_stats(1)["confirmed"] == 1

    # Direct visitors still become verified, just without a referral.
    fresh_db.create_user(4, "direct", "Direct", "C4")
    assert fresh_db.register_referral(4)["referrer"] is None
    assert fresh_db.is_verified(4) is True


def test_bot_messages_are_tracked_and_cleared(fresh_db):
    fresh_db.add_bot_message(9, 9, 101)
    fresh_db.add_bot_message(9, 9, 102)
    assert [row["message_id"] for row in fresh_db.list_bot_messages(9)] == [101, 102]
    fresh_db.clear_bot_messages(9)
    assert fresh_db.list_bot_messages(9) == []


def test_admin_channel_list_overrides_env(fresh_db):
    db.replace_channels(CHANNELS)
    assert [item["chat_id"] for item in settings.channels()] == ["@one", "@two"]
    db.replace_channels([])
    # No admin list -> ENV defaults (configured in .env).
    assert settings.channels() == config.CHANNELS


class FakeStartBot:
    username = "test_bot"

    def __init__(self, statuses):
        self.statuses = statuses
        self.sent = []
        self.deleted = []

    async def get_chat_member(self, chat_id, user_id):
        return FakeMember(*self.statuses[chat_id])

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append((text, kwargs))
        return type("Sent", (), {"message_id": 500 + len(self.sent)})()

    async def delete_message(self, chat_id, message_id):
        self.deleted.append(message_id)


class FakeStartUpdate:
    def __init__(self, user, chat_id=99):
        self.effective_user = user
        self.effective_chat = type("Chat", (), {"id": chat_id})()
        self.replies = []

        async def reply_text(*args, **kwargs):
            self.replies.append((args[0] if args else "", kwargs))

        self.message = type("Message", (), {"reply_text": reply_text})()


class FakeStartContext:
    def __init__(self, bot, args=None):
        self.bot = bot
        self.args = args or []


class FakeQuery:
    def __init__(self, user_id, data, first_name="Boss"):
        self.from_user = FakeUserStub(user_id, "boss", first_name)
        self.data = data
        self.message = type("Msg", (), {"chat_id": 99})()
        self.answers = []
        self.edits = []

    async def answer(self, *args, **kwargs):
        self.answers.append((args, kwargs))

    async def edit_message_text(self, *args, **kwargs):
        self.edits.append((args[0] if args else "", kwargs))

    async def edit_message_reply_markup(self, *args, **kwargs):
        self.edits.append(("MARKUP", kwargs))


class FakeCallbackUpdate:
    def __init__(self, query):
        self.callback_query = query


def test_admin_channel_list_navigates_inside_the_same_message(fresh_db, monkeypatch):
    import asyncio
    from app import handlers

    monkeypatch.setattr(mm, "channels", lambda: CHANNELS)
    context = FakeStartContext(FakeStartBot({}))

    query = FakeQuery(424242, "admin_channels")
    asyncio.run(handlers.admin_channels_callback(FakeCallbackUpdate(query), context))
    assert len(query.edits) == 1
    rows = query.edits[0][1]["reply_markup"].inline_keyboard
    assert len(rows) == len(CHANNELS) + 1
    assert all(len(row) == 1 for row in rows)  # one channel button per row
    assert rows[0][0].url == "https://t.me/one"
    assert rows[-1][0].callback_data == "admin_channels_back"

    back = FakeQuery(424242, "admin_channels_back")
    asyncio.run(handlers.admin_channels_back_callback(FakeCallbackUpdate(back), context))
    assert len(back.edits) == 1  # no extra message was sent
    callbacks = [
        b.callback_data
        for row in back.edits[0][1]["reply_markup"].inline_keyboard
        for b in row
    ]
    assert "admin_channels" in callbacks
    assert "stats" not in callbacks and "claim" not in callbacks


def test_admin_guide_edits_same_message_and_returns(fresh_db, monkeypatch):
    import asyncio
    from app import handlers

    monkeypatch.setattr(mm, "channels", lambda: CHANNELS)
    context = FakeStartContext(FakeStartBot({}))

    help_query = FakeQuery(424242, "admin_help")
    asyncio.run(handlers.admin_help_callback(FakeCallbackUpdate(help_query), context))
    assert len(help_query.edits) == 1
    help_markup = help_query.edits[0][1]["reply_markup"]
    assert help_markup.inline_keyboard[-1][0].callback_data == "admin_channels_back"

    back = FakeQuery(424242, "admin_channels_back")
    asyncio.run(handlers.admin_channels_back_callback(FakeCallbackUpdate(back), context))
    assert len(back.edits) == 1
    assert any(
        b.callback_data == "admin_help"
        for row in back.edits[0][1]["reply_markup"].inline_keyboard
        for b in row
    )


def test_channel_list_is_admin_only(fresh_db, monkeypatch):
    import asyncio
    from app import handlers

    monkeypatch.setattr(mm, "channels", lambda: CHANNELS)
    query = FakeQuery(999_999, "admin_channels")
    asyncio.run(
        handlers.admin_channels_callback(
            FakeCallbackUpdate(query), FakeStartContext(FakeStartBot({}))
        )
    )
    assert query.edits == []


def test_admin_start_skips_the_membership_gate(fresh_db, monkeypatch):
    import asyncio
    from app import handlers

    monkeypatch.setattr(mm, "channels", lambda: CHANNELS)
    user = FakeUserStub(424242, "boss", "Boss")  # ADMIN_IDS in conftest
    bot = FakeStartBot({"@one": ("left",), "@two": ("left",)})
    update = FakeStartUpdate(user)
    asyncio.run(handlers.start(update, FakeStartContext(bot)))

    assert update.replies and not bot.sent
    markup = update.replies[0][1]["reply_markup"]
    callbacks = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert mm.CONFIRM_CALLBACK not in callbacks


def test_start_rechecks_membership_even_for_verified_user(fresh_db, monkeypatch):
    import asyncio
    from app import handlers

    monkeypatch.setattr(mm, "channels", lambda: CHANNELS)
    user = FakeUserStub(88001, "member", "Member")
    fresh_db.create_user(user.id, user.username, user.first_name, "C88001")
    fresh_db.register_referral(user.id)
    assert fresh_db.is_verified(user.id) is True

    bot = FakeStartBot({"@one": ("member",), "@two": ("left",)})
    asyncio.run(handlers.start(FakeStartUpdate(user), FakeStartContext(bot)))
    assert bot.sent
    assert "عضو شوید" in bot.sent[0][0]
    assert bot.sent[0][1]["reply_markup"].inline_keyboard[-1][0].callback_data == mm.CONFIRM_CALLBACK
    assert not any("خوش آمدید" in text for text, _ in bot.sent)


def test_start_welcomes_and_registers_when_all_channels_joined(fresh_db, monkeypatch):
    import asyncio
    from app import handlers

    monkeypatch.setattr(mm, "channels", lambda: CHANNELS)
    fresh_db.create_user(88010, "boss", "Boss", "CBOSS")
    user = FakeUserStub(88011, "guest", "Guest")
    bot = FakeStartBot({"@one": ("member",), "@two": ("member",)})
    asyncio.run(
        handlers.start(FakeStartUpdate(user), FakeStartContext(bot, args=["CBOSS"]))
    )
    assert fresh_db.is_verified(88011) is True
    assert fresh_db.get_stats(88010)["confirmed"] == 1
    assert any("خوش آمدید" in text for text, _ in bot.sent)


def FakeUserStub(user_id, username, first_name):
    return type(
        "User", (), {"id": user_id, "username": username, "first_name": first_name}
    )()


def test_membership_api_confirms_referral_once(client, fresh_db, monkeypatch):
    from tests.test_api import as_user

    async def fake_check(channel_list=None, user_id=0):
        return True, [{"chat_id": "@one", "name": "A", "joined": True}]

    notified = []

    async def fake_notify(referrer_id, referred_name, bot=None):
        notified.append((referrer_id, referred_name))

    monkeypatch.setattr(mm, "check_with_http", fake_check)
    monkeypatch.setattr(mm, "notify_referrer", fake_notify)

    fresh_db.create_user(700001, "boss", "Boss", "C-BOSS")
    fresh_db.create_user(700002, "guest", "Guest", "C-GUEST")
    fresh_db.set_pending_referrer(700002, 700001)

    client = as_user(client, 700002, "guest")
    client.get("/api/me")
    response = client.post("/api/membership/confirm")
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert notified == [(700001, "@guest")]
    assert fresh_db.get_stats(700001)["confirmed"] == 1

    # A second confirmation does not pay twice.
    assert client.post("/api/membership/confirm").json()["ok"] is True
    assert notified == [(700001, "@guest")]
    assert fresh_db.get_stats(700001)["confirmed"] == 1


def test_membership_api_rejects_when_not_joined(client, fresh_db, monkeypatch):
    from tests.test_api import as_user

    async def fake_check(channel_list=None, user_id=0):
        return False, [{"chat_id": "@one", "name": "A", "joined": False}]

    monkeypatch.setattr(mm, "check_with_http", fake_check)
    client = as_user(client, 710001, "guest2")
    client.get("/api/me")
    body = client.post("/api/membership/confirm").json()
    assert body["ok"] is False and body["verified"] is False
    assert db.is_verified(710001) is False

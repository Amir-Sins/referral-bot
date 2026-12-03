"""Bot wiring tests: keyboards, menu registration and stats text."""
from __future__ import annotations

from app import handlers, settings
from app.utils import make_ref_code


class FakeUser:
    def __init__(self, user_id: int, username: str | None = None, first_name: str = "کاربر"):
        self.id = user_id
        self.username = username
        self.first_name = first_name


def test_ref_codes_are_unique():
    codes = {make_ref_code() for _ in range(50)}
    assert len(codes) == 50


def test_get_or_create_user_creates_then_updates(fresh_db):
    user = FakeUser(9001, "first", "نام اول")
    row = handlers.get_or_create_user(user)
    assert row["user_id"] == 9001
    assert row["ref_code"]

    renamed = FakeUser(9001, "second", "نام دوم")
    handlers.get_or_create_user(renamed)
    row = fresh_db.get_user(9001)
    assert row["username"] == "second"
    assert row["first_name"] == "نام دوم"


def test_main_keyboard_has_no_share_claim_stats_or_top():
    markup = handlers.main_keyboard("my_bot", "CODE1")
    callbacks = [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
        if button.callback_data
    ]
    for removed in ("stats", "top", "claim", "check"):
        assert removed not in callbacks
    urls = [button.url for row in markup.inline_keyboard for button in row if button.url]
    assert not any("t.me/share/url" in url for url in urls)


def test_main_keyboard_webapp_button(monkeypatch):
    monkeypatch.setattr(handlers.config, "WEBAPP_URL", "https://app.example.com")
    markup = handlers.main_keyboard("my_bot", "CODE1")
    first_row = markup.inline_keyboard[0]
    assert len(first_row) == 1
    assert first_row[0].web_app.url == "https://app.example.com/?code=CODE1"


def test_webapp_button_always_visible_without_webapp_url(monkeypatch):
    monkeypatch.setattr(handlers.config, "WEBAPP_URL", "")
    markup = handlers.main_keyboard("my_bot", "CODE1")
    first_row = markup.inline_keyboard[0]
    assert len(first_row) == 1
    webapp = first_row[0]
    assert webapp.web_app is None
    assert webapp.url == "https://t.me/my_bot?startapp=web"


def test_admin_keyboard_has_channel_list_button(monkeypatch):
    monkeypatch.setattr(handlers.config, "WEBAPP_URL", "https://app.example.com")
    markup = handlers.admin_keyboard("my_bot", "CODE1")
    first_row = markup.inline_keyboard[0]
    assert len(first_row) == 2
    assert first_row[0].web_app is not None
    assert first_row[1].callback_data == "admin_channels"
    assert "لیست کانال" in first_row[1].text

    second_row = markup.inline_keyboard[1]
    assert "startgroup=true" in second_row[0].url
    assert second_row[1].callback_data == "admin_help"
    assert "راهنما" in second_row[1].text


def test_stats_text_uses_configured_threshold(fresh_db):
    fresh_db.create_user(9002, "s", "S", "CODESTAT")
    fresh_db.set_setting("reward_threshold", "4")
    text = handlers.stats_text(9002, "my_bot", "CODESTAT")
    assert "0/4" in text
    assert "start=CODESTAT" in text


def test_channel_helpers_fall_back_to_settings(fresh_db):
    fresh_db.set_setting("channel_id", "@chan")
    fresh_db.set_setting("channel_invite_link", "https://t.me/+abc")
    fresh_db.set_setting("bot_username", "my_bot")
    assert handlers.channel_id() == "@chan"
    assert handlers.invite_link() == "https://t.me/+abc"
    assert settings.ref_link("CODE").endswith("?start=CODE")


def test_application_registers_all_handlers():
    from app.bot import build_application

    app = build_application()
    commands = []
    for group in app.handlers.values():
        for handler in group:
            for name in getattr(handler, "commands", []) or []:
                commands.append(name)
    assert {"start", "app", "stats", "top", "setchannel", "help"} <= set(commands)

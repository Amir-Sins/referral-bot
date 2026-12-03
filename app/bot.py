"""Telegram bot application: handlers, menu button and polling entrypoint."""
from __future__ import annotations

import asyncio
import logging

from telegram import MenuButtonWebApp, WebAppInfo
from telegram.ext import (
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    ChatJoinRequestHandler,
    ChatMemberHandler,
    CommandHandler,
    MessageHandler,
    filters,
)

from . import config
from . import database as db
from . import realtime
from . import settings
from .handlers import (
    addconfig_command,
    admin_channels_back_callback,
    admin_grant_callback,
    admin_channels_callback,
    admin_help_callback,
    app_command,
    channel_command,
    channel_info_callback,
    check_ok_callback,
    claim_callback,
    confirm_membership_callback,
    config_command,
    error_handler,
    help_command,
    invite_command,
    join_request,
    my_chat_member,
    myconfigs_command,
    new_chat_members,
    open_webapp_callback,
    owner_changed,
    setchannel_command,
    show_help_callback,
    stock_command,
    start,
    stats_callback,
    stats_command,
    top_callback,
    top_command,
)

logger = logging.getLogger(__name__)


async def _post_init(app: Application) -> None:
    """Remember the bot username and point the menu button at the web app."""
    username = app.bot.username
    if username:
        db.set_setting("bot_username", username)
    if config.WEBAPP_URL.startswith("https://"):
        try:
            await app.bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(
                    text="داشبورد", web_app=WebAppInfo(url=f"{config.WEBAPP_URL}/")
                )
            )
        except Exception as exc:  # pragma: no cover - network only
            logger.warning("Could not set menu button: %s", exc)
    # One background consumer for events written by the web process.
    asyncio.create_task(realtime.event_poller(application=app))
    logger.info("Bot @%s ready", username)


def build_application() -> Application:
    app = ApplicationBuilder().token(config.BOT_TOKEN).post_init(_post_init).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("app", app_command))
    app.add_handler(CommandHandler("invite", invite_command))
    app.add_handler(CommandHandler("stats", stats_command))
    app.add_handler(CommandHandler("top", top_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("channel", channel_command))
    app.add_handler(CommandHandler("setchannel", setchannel_command))
    app.add_handler(CommandHandler("config", config_command))
    app.add_handler(CommandHandler("myconfigs", myconfigs_command))
    app.add_handler(CommandHandler("addconfig", addconfig_command))
    app.add_handler(CommandHandler("stock", stock_command))

    app.add_handler(CallbackQueryHandler(confirm_membership_callback, pattern="^confirm_membership$"))
    # Old messages may still carry the previous callback data.
    app.add_handler(CallbackQueryHandler(confirm_membership_callback, pattern="^check$"))
    app.add_handler(CallbackQueryHandler(channel_info_callback, pattern="^channel_info:"))
    app.add_handler(CallbackQueryHandler(show_help_callback, pattern="^show_help$"))
    app.add_handler(CallbackQueryHandler(admin_help_callback, pattern="^admin_help$"))
    app.add_handler(
        CallbackQueryHandler(admin_grant_callback, pattern=r"^admin_grant:-?\d+$")
    )
    app.add_handler(CallbackQueryHandler(admin_channels_callback, pattern="^admin_channels$"))
    app.add_handler(
        CallbackQueryHandler(admin_channels_back_callback, pattern="^admin_channels_back$")
    )
    app.add_handler(CallbackQueryHandler(check_ok_callback, pattern="^check_ok$"))
    app.add_handler(CallbackQueryHandler(open_webapp_callback, pattern="^open_webapp$"))
    app.add_handler(CallbackQueryHandler(stats_callback, pattern="^stats$"))
    app.add_handler(CallbackQueryHandler(top_callback, pattern="^top$"))
    app.add_handler(CallbackQueryHandler(claim_callback, pattern="^claim$"))

    # فقط مختص چنل خصوصی: بوت باید ادمین باشد
    app.add_handler(ChatJoinRequestHandler(join_request))
    app.add_handler(
        ChatMemberHandler(my_chat_member, chat_member_types=ChatMemberHandler.MY_CHAT_MEMBER)
    )
    app.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, new_chat_members))
    app.add_handler(
        ChatMemberHandler(owner_changed, chat_member_types=ChatMemberHandler.CHAT_MEMBER)
    )

    app.add_error_handler(error_handler)
    return app


def run_bot() -> None:
    if not config.BOT_TOKEN:
        raise SystemExit(
            "❌ BOT_TOKEN تنظیم نشده است. ابتدا فایل .env رو از .env.example کپی و پر کنید."
        )
    db.init_db()
    app = build_application()
    logger.info("✅ ربات در حال اجراست ... (Ctrl+C برای توقف)")
    app.run_polling(
        drop_pending_updates=True,
        allowed_updates=[
            "message", "callback_query", "chat_join_request",
            "my_chat_member", "chat_member",
        ],
    )
    logger.info("Bot stopped")


__all__ = ["build_application", "run_bot", "settings"]

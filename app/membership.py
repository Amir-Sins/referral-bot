"""Channel-membership gate shared by the Telegram bot and the web app.

Both processes import this module: the bot uses ``check_with_bot`` (python-
telegram-bot) while the Mini App uses ``check_with_http`` (raw Bot API over
HTTP). They write the result to the same database through ``database.py``.
"""
from __future__ import annotations

import asyncio
import html
import logging
from urllib.parse import quote

import httpx
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
from telegram.constants import KeyboardButtonStyle

from . import config
from . import settings

logger = logging.getLogger(__name__)

CONFIRM_CALLBACK = "confirm_membership"
HELP_CALLBACK = "show_help"
CHANNEL_INFO_CALLBACK = "channel_info"

JOINED_STATUSES = {"member", "administrator", "creator"}


def channels() -> list[dict]:
    return settings.channels()


def _status_ok(status: str, is_member: bool = False) -> bool:
    return status in JOINED_STATUSES or (status == "restricted" and bool(is_member))


def gate_text() -> str:
    return (
        "🔒 <b>برای استفاده از ربات ابتدا در چنلهای زیر عضو شوید</b>\n\n"
        "لطفاً ابتدا در تمام چنلهای زیر عضو شوید، سپس دکمهٔ سبز «تایید عضویت» "
        "را در پایین بزنید."
    )


def _channel_button(item: dict, index: int) -> InlineKeyboardButton:
    name = str(item.get("name") or item["chat_id"])
    # Telegram allows at most 64 characters of inline button text.
    label = f"📢 {name[:58]}"
    invite = (item.get("invite_link") or "").strip()
    chat_id = str(item.get("chat_id") or "").strip()
    if invite:
        return InlineKeyboardButton(label, url=invite)
    if chat_id.startswith("@"):
        return InlineKeyboardButton(label, url=f"https://t.me/{chat_id[1:]}")
    return InlineKeyboardButton(label, callback_data=f"{CHANNEL_INFO_CALLBACK}:{index}")


def gate_keyboard(channel_list: list[dict] | None = None, *, error: bool = False):
    """One glass button per channel + a green (or red) confirm button below."""
    channel_list = channels() if channel_list is None else channel_list
    buttons = [[_channel_button(item, index)] for index, item in enumerate(channel_list)]
    confirm = (
        InlineKeyboardButton(
            "❌ عضو همه چنل ها نشده اید",
            callback_data=CONFIRM_CALLBACK,
            style=KeyboardButtonStyle.DANGER,
        )
        if error
        else InlineKeyboardButton(
            "✅ تایید عضویت",
            callback_data=CONFIRM_CALLBACK,
            style=KeyboardButtonStyle.SUCCESS,
        )
    )
    buttons.append([confirm])
    return InlineKeyboardMarkup(buttons)


def welcome_keyboard(bot_username: str = "", code: str = "") -> InlineKeyboardMarkup:
    """Glass buttons shown after a successful membership check."""
    username = (bot_username or settings.bot_username()).lstrip("@")
    buttons = []
    if username:
        buttons.append([
            InlineKeyboardButton(
                "➕ افزودن به گروه یا چنل",
                url=f"https://t.me/{username}?startgroup=true",
            )
        ])
    row = []
    if config.WEBAPP_URL.startswith("https://"):
        base = f"{config.WEBAPP_URL}/"
        url = f"{base}?code={quote(code, safe='')}" if code else base
        row.append(
            InlineKeyboardButton(
                "📱 باز کردن وب اپ", web_app=WebAppInfo(url=url)
            )
        )
    elif username:
        row.append(
            InlineKeyboardButton(
                "📱 باز کردن وب اپ", url=f"https://t.me/{username}?startapp=web"
            )
        )
    row.append(InlineKeyboardButton("📖 راهنما", callback_data=HELP_CALLBACK))
    buttons.append(row)
    return InlineKeyboardMarkup(buttons)


def welcome_text(first_name: str) -> str:
    name = html.escape(first_name or "دوست من")
    return (
        f"🎉 <b>خوش آمدید {name}!</b>\n\n"
        "عضویت شما تایید شد و میتوانید از تمام امکانات ربات استفاده کنید.\n"
        "لینک دعوت اختصاصی، آمار، جدول برترینها و دریافت کانفیگ در دسترس شماست."
    )


async def check_with_bot(bot, channel_list: list[dict] | None = None, user_id: int = 0):
    """Return ``(all_joined, details)`` using the running bot instance."""
    channel_list = channels() if channel_list is None else channel_list
    if not channel_list:
        return False, []
    details = []
    for item in channel_list:
        joined = False
        try:
            member = await bot.get_chat_member(chat_id=item["chat_id"], user_id=user_id)
            joined = _status_ok(str(member.status), bool(getattr(member, "is_member", False)))
        except Exception as exc:  # bot not admin, wrong chat id, ...
            logger.debug("Membership check failed for %s: %s", item["chat_id"], exc)
        details.append({**item, "joined": joined})
    return all(row["joined"] for row in details), details


async def check_with_http(channel_list: list[dict] | None = None, user_id: int = 0):
    """Same check for the web process, which has no telegram.ext Application."""
    channel_list = channels() if channel_list is None else channel_list
    if not channel_list or not config.BOT_TOKEN:
        return False, []
    url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/getChatMember"
    details = []
    async with httpx.AsyncClient(timeout=10) as client:
        for item in channel_list:
            joined = False
            try:
                response = await client.post(
                    url, json={"chat_id": item["chat_id"], "user_id": user_id}
                )
                data = response.json()
                if data.get("ok"):
                    result = data.get("result") or {}
                    joined = _status_ok(
                        str(result.get("status") or ""), bool(result.get("is_member"))
                    )
            except Exception as exc:  # pragma: no cover - network only
                logger.debug("HTTP membership check failed for %s: %s", item["chat_id"], exc)
            details.append({**item, "joined": joined})
    return all(row["joined"] for row in details), details


async def notify_referrer(referrer_id: int, referred_name: str, bot=None) -> bool:
    """Send the exact '+1' private message to the inviter."""
    name = html.escape(referred_name or "کاربر")
    text = f"+1 امتیاز\nکاربر {name} با موفقیت با لینک شما عضو شد"
    try:
        if bot is not None:
            await bot.send_message(
                chat_id=referrer_id, text=text, parse_mode="HTML"
            )
        else:
            async with httpx.AsyncClient(timeout=10) as client:
                await client.post(
                    f"https://api.telegram.org/bot{config.BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": referrer_id,
                        "text": text,
                        "parse_mode": "HTML",
                    },
                )
        return True
    except Exception as exc:  # pragma: no cover - network only
        logger.debug("Could not notify referrer %s: %s", referrer_id, exc)
        return False


async def delete_messages(bot, chat_id: int, message_ids: list[int]) -> None:
    """Remove every bot message that led to the successful verification."""
    for message_id in set(message_ids):
        try:
            await bot.delete_message(chat_id=chat_id, message_id=message_id)
        except Exception as exc:  # already deleted / too old / no permission
            logger.debug("Could not delete message %s: %s", message_id, exc)


async def restore_gate_button(bot, chat_id: int, message_id: int,
                              channel_list: list[dict] | None = None) -> None:
    """Show the red error button for 3 seconds, then restore the green one."""
    await asyncio.sleep(3)
    try:
        await bot.edit_message_reply_markup(
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=gate_keyboard(channel_list),
        )
    except Exception as exc:  # message gone or user already verified meanwhile
        logger.debug("Could not restore gate button: %s", exc)

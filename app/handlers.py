"""Telegram handlers for the referral bot."""
from __future__ import annotations

import asyncio
import html
import logging
import secrets
from urllib.parse import quote

from telegram import (
    ChatMember,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
    WebAppInfo,
)
from telegram.constants import KeyboardButtonStyle, ParseMode
from telegram.ext import ContextTypes

from . import config
from . import database as db
from . import membership as mm
from . import realtime as rt
from . import services
from . import settings

logger = logging.getLogger(__name__)

MEMBER_STATUSES = {
    ChatMember.MEMBER,
    ChatMember.ADMINISTRATOR,
    ChatMember.OWNER,
}

def webapp_available() -> bool:
    """Read the setting at call time so runtime changes are picked up."""
    return config.WEBAPP_URL.startswith("https://")


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def make_ref_code() -> str:
    """A short, unguessable token used in the deep link."""
    return secrets.token_urlsafe(9)


def get_or_create_user(user) -> dict:
    """Thin wrapper kept for callers; the rule lives in the shared service."""
    return services.get_or_create_user(user)


def channel_id() -> str:
    return settings.channel_id()


def invite_link() -> str:
    return settings.invite_link()


def ref_link(bot_username: str, code: str) -> str:
    return f"https://t.me/{bot_username}?start={code}"


def is_admin(user_id: int) -> bool:
    return user_id in config.ADMIN_IDS


def webapp_url(code: str = "") -> str:
    base = f"{config.WEBAPP_URL}/"
    return f"{base}?code={quote(code, safe='')}" if code else base


def webapp_button(code: str = "", bot_username: str = "") -> InlineKeyboardButton:
    """Button that opens the Mini App.

    A native WebApp button is used when a public HTTPS URL is configured.
    Otherwise we fall back to Telegram's ``startapp`` deep link so the button
    is never missing from the welcome keyboard.
    """
    label = "📱 باز کردن وب‌اپ"
    if webapp_available():
        # No explicit style: plain WebApp buttons work on every Bot API
        # version and avoid `Button_type_invalid` on stricter gateways.
        return InlineKeyboardButton(label, web_app=WebAppInfo(url=webapp_url(code)))
    username = (bot_username or settings.bot_username()).lstrip("@")
    if username:
        return InlineKeyboardButton(label, url=f"https://t.me/{username}?startapp=web")
    return InlineKeyboardButton(label, callback_data="open_webapp")


async def check_membership(bot, user_id: int):
    """True / False, or None when no channel is configured."""
    chat = channel_id()
    if not chat:
        return None
    try:
        member = await bot.get_chat_member(chat_id=chat, user_id=user_id)
        return member.status in MEMBER_STATUSES
    except Exception as exc:
        logger.debug("Membership check failed for %s: %s", user_id, exc)
        return False


async def send_membership_gate(bot, chat_id: int, user) -> None:
    """Send the single 'join these channels first' message and remember it."""
    channels = mm.channels()
    lines = [mm.gate_text()]
    for item in channels:
        lines.append(f"• {html.escape(item.get('name') or item['chat_id'])}")
    text = "\n".join(lines)
    try:
        message = await bot.send_message(
            chat_id=chat_id, text=text, parse_mode=ParseMode.HTML,
            reply_markup=mm.gate_keyboard(channels),
        )
    except Exception as exc:
        logger.warning("Gate keyboard failed (%s); markup=%s", exc,
                       mm.gate_keyboard(channels).to_dict())
        message = await bot.send_message(chat_id=chat_id, text=text)
    db.add_bot_message(user.id, chat_id, message.message_id)


async def check_all_channels(context: ContextTypes.DEFAULT_TYPE, user_id: int):
    """Server-side membership check; returns (all_joined, per_chat details)."""
    if is_admin(user_id):
        return True, []
    channel_list = mm.channels()
    if not channel_list:
        return True, []
    return await mm.check_with_bot(context.bot, channel_list, user_id)


async def membership_ok(context: ContextTypes.DEFAULT_TYPE, user_id: int) -> bool:
    joined, _ = await check_all_channels(context, user_id)
    return joined


async def ensure_verified(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Block bot features unless membership is still valid right now."""
    user = update.effective_user
    if is_admin(user.id):
        return True
    if db.is_verified(user.id) and await membership_ok(context, user.id):
        return True
    await send_membership_gate(context.bot, update.effective_chat.id, user)
    return False


async def finish_verification(context: ContextTypes.DEFAULT_TYPE, chat_id: int, user,
                              message_id: int | None = None,
                              results: list[tuple[str, bool]] | None = None) -> None:
    """Credit the invite once via the shared service, then send the welcome."""
    verified = services.confirm_membership(user.id, results or [])
    rt.publish("membership_verified", {"user_id": user.id})
    if verified.get("referrer"):
        await mm.notify_referrer(
            verified["referrer"]["user_id"], verified["referred_name"], bot=context.bot
        )
    ids = [item["message_id"] for item in db.list_bot_messages(user.id)]
    if message_id is not None:
        ids.append(message_id)
    await mm.delete_messages(context.bot, chat_id, ids)
    db.clear_bot_messages(user.id)
    await send_welcome(context, chat_id, user)


async def send_welcome(context: ContextTypes.DEFAULT_TYPE, chat_id: int, user,
                       message=None) -> None:
    """Send the welcome message with the three glass buttons."""
    row = db.get_user(user.id) or {}
    code = row.get("ref_code", "")
    markup = mm.welcome_keyboard(context.bot.username, code)
    text = mm.welcome_text(getattr(user, "first_name", "") or "دوست من")
    link = ref_link(context.bot.username, code)
    if link:
        text += f"\n\n🔗 <b>لینک دعوت تو:</b>\n<code>{link}</code>"
    try:
        if message is not None:
            await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
        else:
            await context.bot.send_message(
                chat_id=chat_id, text=text, parse_mode=ParseMode.HTML, reply_markup=markup
            )
    except Exception as exc:  # never leave the user without the welcome text
        logger.warning("Welcome keyboard failed (%s); markup=%s", exc, markup.to_dict() if markup else None)
        if message is not None:
            await message.reply_text(text, parse_mode=ParseMode.HTML)
        else:
            await context.bot.send_message(chat_id=chat_id, text=text, parse_mode=ParseMode.HTML)


async def notify_referrer(context: ContextTypes.DEFAULT_TYPE, referred_id: int) -> None:
    """Tell the inviter that one of their referrals was confirmed."""
    referral = db.get_referral(referred_id)
    if not referral or referral["status"] != "confirmed":
        return
    try:
        await context.bot.send_message(
            chat_id=referral["referrer_id"],
            text=(
                "🎉 <b>یکی از دعوت‌هایت تایید شد!</b>\n\n"
                f"👤 کاربر: {referred_id}\n"
                "✅ امتیاز تو یه واحد زیاد شد.\n"
                "برای دیدن آمار، دستور /stats رو بزن."
            ),
            parse_mode=ParseMode.HTML,
        )
    except Exception as exc:
        logger.debug("Could not notify referrer: %s", exc)


def main_keyboard(bot_username: str, code: str, show_check: bool = True):
    """Minimal bot keyboard: only the Mini App plus channel shortcuts.

    Share / config / stats / leaderboard buttons were removed on purpose;
    those features live in the web app now.
    """
    buttons = [[webapp_button(code, bot_username)]]

    row = []
    for item in mm.channels():
        if item.get("invite_link"):
            row.append(
                InlineKeyboardButton(
                    f"📢 {item.get('name') or item['chat_id']}", url=item["invite_link"]
                )
            )
    if row:
        buttons.append(row)
    return InlineKeyboardMarkup(buttons)


def admin_keyboard(bot_username: str, code: str = "") -> InlineKeyboardMarkup:
    """Admin menu: Mini App + channel list, then add-to-group + guide."""
    username = (bot_username or settings.bot_username()).lstrip("@")
    buttons = [[
        webapp_button(code, bot_username),
        InlineKeyboardButton("📋 لیست کانال ها", callback_data="admin_channels"),
    ]]
    row = []
    if username:
        row.append(
            InlineKeyboardButton(
                "➕ افزودن به گروه یا چنل",
                url=f"https://t.me/{username}?startgroup=true",
            )
        )
    row.append(InlineKeyboardButton("📖 راهنما", callback_data="admin_help"))
    buttons.append(row)
    return InlineKeyboardMarkup(buttons)


def admin_start_text(first_name: str) -> str:
    return (
        f"👋 سلام {html.escape(first_name or 'دوست من')}!\n\n"
        "شما ادمین ربات هستید؛ دسترسی کامل فعال است."
    )


def success_keyboard(bot_username: str, code: str) -> InlineKeyboardMarkup:
    """همان کیبورد معمولی، ولی دکمهٔ بررسی عضویت آبی (PRIMARY) شده است."""
    keyboard = main_keyboard(bot_username, code, show_check=False)
    blue_button = InlineKeyboardButton(
        "✅ عضویت موفق",
        callback_data="check_ok",
        style=KeyboardButtonStyle.PRIMARY,  # آبی
    )
    buttons = list(keyboard.inline_keyboard) + [[blue_button]]
    return InlineKeyboardMarkup(buttons)


async def restore_check_button(bot, chat_id: int, message_id: int, code: str) -> None:
    """بعد از ۳ ثانیه دکمهٔ آبی را برمی‌گرداند به حالت عادی (بدون دکمهٔ بررسی)."""
    await asyncio.sleep(3)
    try:
        await bot.edit_message_reply_markup(
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=main_keyboard(bot.username, code, show_check=False),
        )
    except Exception as exc:
        logger.debug("Could not restore keyboard: %s", exc)


def stats_text(user_id: int, bot_username: str, code: str) -> str:
    stats = db.get_stats(user_id)
    threshold = settings.reward_threshold()
    progress = min(stats["confirmed"], threshold)
    bar = "█" * progress + "░" * (threshold - progress)
    return (
        f"🔗 <b>لینک دعوت اختصاصی تو:</b>\n<code>{ref_link(bot_username, code)}</code>\n\n"
        f"📊 <b>آمار تو:</b>\n"
        f"✅ دعوت تاییدشده: {stats['confirmed']}\n"
        f"⏳ در انتظار عضویت: {stats['pending']}\n"
        f"🏅 رتبه: {stats['rank'] or '-'}\n"
        f"🎁 پیشرفت جایزه: [{bar}] {progress}/{threshold}\n\n"
        "هر بار که کسی که دعوتش کردی عضو چنل بشه، امتیازت یه واحد زیاد میشه."
    )


# --------------------------------------------------------------------------- #
# VPN config rewards
# --------------------------------------------------------------------------- #
REASON_TEXT = {
    "blocked": "⛔ دسترسی شما به دریافت کانفیگ مسدود شده است. با پشتیبانی تماس بگیرید.",
    "daily_limit": "⏳ سهمیهٔ امروزت را استفاده کرده‌ای. فردا دوباره سر بزن.",
    "insufficient": "🔒 امتیاز کافی نداری. با دعوت دوستانت امتیاز جمع کن.",
    "out_of_stock": "📦 موجودی فعلاً تمام شده؛ درخواستت ثبت شد و به‌محض شارژ برایت می‌فرستیم.",
}


def reward_text(user_id: int) -> str:
    """Show the member where they stand before claiming a config."""
    state = db.reward_state(user_id)
    cost = state["cost"]
    ready = min(state["confirmed"] - state["spent"], cost)
    bar = "█" * max(0, ready) + "░" * max(0, cost - ready)
    lines = [
        "🎁 <b>دریافت کانفیگ VPN</b>",
        "",
        f"✅ دعوت تاییدشده: {state['confirmed']}",
        f"💎 امتیاز قابل استفاده: {state['balance']}",
        f"🎯 پیشرفت تا کانفیگ بعدی: [{bar}] {max(0, ready)}/{cost}",
        f"📦 موجودی استخر: {state['stock']} کانفیگ",
        f"🔁 سهمیه امروز: {max(0, state['remaining_today'])} از {state['daily_limit']}",
    ]
    if state["free"] and state["trial_enabled"]:
        lines.append("\n🎉 <b>اولین کانفیگت رایگان است!</b>")
    if state["configs"]:
        lines.append(f"\n🗂 کانفیگ‌های قبلی: {len(state['configs'])} (با /myconfigs ببین)")
    if state["waiting_request"]:
        lines.append("\n⏳ درخواستت در صف انتظار شارژ است.")
    if not state["can_claim"] and state["reason"] in REASON_TEXT:
        lines.append("\n" + REASON_TEXT[state["reason"]])
    lines.append("\nهر کانفیگ فقط یک‌بار تحویل داده می‌شود؛ آن را با کسی به اشتراک نگذار.")
    return "\n".join(lines)


def reward_keyboard(state: dict | None = None) -> InlineKeyboardMarkup:
    """No claim button: configs are handled inside the Mini App."""
    return InlineKeyboardMarkup([[webapp_button()]])


def config_message(result: dict) -> str:
    item = result["config"]
    uri = html.escape(item["uri"])
    label = html.escape(item.get("label") or item.get("kind") or "کانفیگ")
    price = "رایگان" if result["free"] else f"{result['price']} امتیاز"
    return (
        f"✅ <b>کانفیگ شما آماده است</b> — {label}\n\n"
        f"<code>{uri}</code>\n\n"
        f"💰 هزینه: {price}\n"
        f"💎 امتیاز باقی‌مانده: {result['balance']}\n\n"
        "📲 این متن را در برنامهٔ VPN خود (v2rayNG، Streisand، …) وارد کن.\n"
        "⚠️ این کانفیگ مخصوص خودت است؛ منتشر کردنش باعث مسدود شدن حساب می‌شود."
    )


def _display_name(username, first_name, user_id: int) -> str:
    if username:
        return f"@{username}"
    return first_name or f"کاربر {user_id}"


def top_text() -> str:
    rows = db.get_top(10)
    if not rows:
        return "🏆 <b>جدول برترین‌ها</b>\n\nهنوز هیچ دعوت تاییدشده‌ای ثبت نشده است."
    lines = ["🏆 <b>جدول برترین دعوت‌کنندگان</b>\n"]
    for i, row in enumerate(rows, start=1):
        name = _display_name(row["username"], row["first_name"], row["user_id"])
        lines.append(f"{i}. {name} — {row['cnt']} دعوت ✅")
    return "\n".join(lines)


HELP_TEXT = (
    "🤖 <b>ربات دعوت و دریافت کانفیگ</b>\n\n"
    "<b>دستورات:</b>\n"
    "/start — شروع و دریافت لینک دعوت اختصاصی\n"
    "/config — دریافت کانفیگ VPN با امتیاز دعوت\n"
    "/myconfigs — کانفیگ‌هایی که تا حالا گرفتی\n"
    "/app — باز کردن داشبورد وب‌اپ\n"
    "/invite — نمایش لینک دعوت و آمار تو\n"
    "/stats — آمار دقیق و رتبه تو\n"
    "/top — جدول برترین دعوت‌کنندگان\n"
    "/channel — لینک عضویت در چنل\n"
    "/help — همین راهنما\n\n"
    "<b>مدیریت (Admin):</b>\n"
    "/setchannel &lt;@channel|id&gt; [invite_link] — تنظیم چنل\n"
    "/addconfig &lt;uri&gt; [uri ...] — افزودن کانفیگ به استخر\n"
    "/stock — موجودی استخر و صف درخواست‌ها\n\n"
    "<b>نحوه کار:</b>\n"
    "لینک اختصاصیات رو به دوستانت بده. اونها با زدن لینک وارد ربات میشوند، "
    "سپس باید در تمام چنلهای اعلامشده عضو شوند و دکمهٔ سبز «تایید عضویت» را بزنند. "
    "پس از تایید واقعی عضویت، دعوتشان ثبت و امتیازت زیاد میشود. "
    "هر چند امتیاز یک کانفیگ VPN میگیری."
)


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    row = get_or_create_user(user)
    chat = update.effective_chat

    # The bot owner/admins never see the membership gate.
    if is_admin(user.id):
        text = admin_start_text(user.first_name)
        try:
            await update.message.reply_text(
                text,
                parse_mode=ParseMode.HTML,
                reply_markup=admin_keyboard(context.bot.username, row["ref_code"]),
            )
        except Exception as exc:  # e.g. 400 Button_type_invalid
            logger.warning(
                "Admin start keyboard failed (%s); markup=%s", exc,
                admin_keyboard(context.bot.username, row["ref_code"]).to_dict(),
            )
            try:
                await update.message.reply_text(text, parse_mode=ParseMode.HTML)
            except Exception as second:
                logger.warning("Plain admin start also failed: %s", second)
                db.queue_retry("admin_start", {"chat_id": chat.id})
        return

    # The referral is only credited after the membership check succeeds, so
    # the deep link is stored as "pending" for now. A returning member can
    # never be re-attributed to a different inviter.
    ref_code = context.args[0] if context.args else None
    if ref_code and not db.is_verified(user.id):
        services.set_pending_referrer(user.id, ref_code)

    # Check the real membership on every /start. Even a previously verified
    # member must still be in all channels before the bot opens up.
    joined, details = await check_all_channels(context, user.id)
    if not joined:
        await send_membership_gate(context.bot, chat.id, user)
        return
    results = [(item["chat_id"], item["joined"]) for item in details]

    if db.is_verified(user.id):
        previous = db.list_bot_messages(user.id)
        await mm.delete_messages(
            context.bot, chat.id, [item["message_id"] for item in previous]
        )
        db.clear_bot_messages(user.id)
        await send_welcome(context, chat.id, user)
        return

    # Membership is confirmed: credit the invite (first time only) and welcome.
    await finish_verification(context, chat.id, user, results=results)


async def app_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Open the web dashboard as a Telegram Mini App."""
    if not await ensure_verified(update, context):
        return
    user = update.effective_user
    row = get_or_create_user(user)
    await update.message.reply_text(
        "📱 <b>داشبورد تو</b>\n\nلینک دعوت، آمار، برترینها و پنل مدیریت در وباپ.",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[webapp_button(row["ref_code"])]]),
    )


async def invite_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_verified(update, context):
        return
    user = update.effective_user
    row = get_or_create_user(user)
    await update.message.reply_text(
        stats_text(user.id, context.bot.username, row["ref_code"]),
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(context.bot.username, row["ref_code"]),
    )


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_verified(update, context):
        return
    user = update.effective_user
    row = get_or_create_user(user)
    await update.message.reply_text(
        stats_text(user.id, context.bot.username, row["ref_code"]),
        parse_mode=ParseMode.HTML,
    )


async def top_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_verified(update, context):
        return
    await update.message.reply_text(top_text(), parse_mode=ParseMode.HTML)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, parse_mode=ParseMode.HTML)


async def channel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_verified(update, context):
        return
    link = invite_link()
    await update.message.reply_text(
        f"🌐 لینک عضویت در چنل:\n{link}" if link else "⚠️ لینک چنل هنوز تنظیم نشده است."
    )


async def config_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the member's points and hand out a config when they can afford it."""
    if not await ensure_verified(update, context):
        return
    user = update.effective_user
    get_or_create_user(user)
    state = db.reward_state(user.id)
    await update.message.reply_text(
        reward_text(user.id),
        parse_mode=ParseMode.HTML,
        reply_markup=reward_keyboard(state),
    )


async def myconfigs_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_verified(update, context):
        return
    user = update.effective_user
    get_or_create_user(user)
    state = db.reward_state(user.id)
    configs = state["configs"][:5]
    if not configs:
        await update.message.reply_text(
            "📭 هنوز کانفیگی نگرفته‌ای. با دعوت دوستانت امتیاز جمع کن و /config را بزن."
        )
        return
    lines = ["🗂 <b>کانفیگ‌های تو</b>\n"]
    for item in configs:
        uri = item.get("uri")
        if not uri:
            continue
        label = html.escape(item.get("label") or item.get("kind") or "کانفیگ")
        lines.append(f"<b>{label}</b>\n<code>{html.escape(uri)}</code>\n")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def addconfig_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin: push one or more sharing URIs into the stock."""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ فقط ادمین می‌تونه از این دستور استفاده کنه.")
        return
    uris = [arg for arg in context.args if "://" in arg]
    if not uris:
        await update.message.reply_text(
            "استفاده: <code>/addconfig vless://... vmess://...</code>\n"
            "می‌تونی چند کانفیگ را با هم و در چند پیام پشت سر هم اضافه کنی.",
            parse_mode=ParseMode.HTML,
        )
        return
    result = db.add_configs(uris, points_cost=settings.config_cost())
    await update.message.reply_text(
        f"✅ افزوده شد: {result['added']}\n"
        f"♻️ تکراری: {result['skipped']}\n"
        f"⚠️ نامعتبر: {result['invalid']}\n"
        f"📦 موجودی استخر: {db.stock_count()}"
    )


async def stock_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ فقط ادمین می‌تونه از این دستور استفاده کنه.")
        return
    stats = db.config_stats()
    waiting = db.waiting_requests(10)
    lines = [
        "📦 <b>وضعیت استخر کانفیگ</b>\n",
        f"✅ آماده تحویل: {stats['available']}",
        f"🎁 تحویل‌شده: {stats['assigned']}",
        f"🚫 غیرفعال: {stats['disabled']}",
        f"⏳ صف انتظار: {stats['waiting']}\n",
    ]
    for item in waiting:
        name = _display_name(item.get("username"), item.get("first_name"), item["user_id"])
        lines.append(f"• {name} — {item['created_at'][:16]}")
    if stats["waiting"]:
        lines.append("\nبرای تحویل دستی از پنل وب (بخش کانفیگ‌ها) استفاده کن.")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def setchannel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ فقط ادمین می‌تونه از این دستور استفاده کنه.")
        return
    if not context.args:
        await update.message.reply_text(
            "استفاده: <code>/setchannel @your_channel https://t.me/your_channel</code>\n"
            "آیدی چنل اجباریه، لینک دعوت اختیاریه.",
            parse_mode=ParseMode.HTML,
        )
        return
    db.set_setting("channel_id", context.args[0])
    if len(context.args) > 1:
        db.set_setting("channel_invite_link", context.args[1])
    await update.message.reply_text(
        f"✅ چنل روی <code>{context.args[0]}</code> تنظیم شد.\n"
        f"لینک دعوت: {invite_link() or 'تنظیم نشده'}",
        parse_mode=ParseMode.HTML,
    )


# --------------------------------------------------------------------------- #
# Callback queries
# --------------------------------------------------------------------------- #
async def confirm_membership_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Validate every channel, then either show a red button or welcome the user."""
    query = update.callback_query
    user = query.from_user
    await query.answer()

    channel_list = mm.channels()
    if not channel_list:
        await query.answer("⚠️ چنلها هنوز توسط ادمین تنظیم نشدهاند.", show_alert=True)
        return

    chat_id = query.message.chat_id
    message_id = query.message.message_id

    joined, details = await mm.check_with_bot(context.bot, channel_list, user.id)
    if not joined:
        # Keep the red error button for three seconds, then restore the green one.
        await query.edit_message_reply_markup(
            reply_markup=mm.gate_keyboard(channel_list, error=True)
        )
        asyncio.create_task(
            mm.restore_gate_button(context.bot, chat_id, message_id, channel_list)
        )
        return

    # Even a previously verified member must still be in every channel.
    if db.is_verified(user.id):
        previous = db.list_bot_messages(user.id)
        ids = [item["message_id"] for item in previous] + [message_id]
        await mm.delete_messages(context.bot, chat_id, ids)
        db.clear_bot_messages(user.id)
        await send_welcome(context, chat_id, user)
        return

    await finish_verification(
        context, chat_id, user, message_id,
        results=[(item["chat_id"], item["joined"]) for item in details],
    )


async def show_help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    markup = mm.welcome_keyboard(context.bot.username)
    try:
        await query.edit_message_text(
            HELP_TEXT, parse_mode=ParseMode.HTML, reply_markup=markup
        )
    except Exception:  # message unchanged / too old
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text=HELP_TEXT,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )


async def admin_channels_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin-only: replace the current message with the mandatory channel list."""
    query = update.callback_query
    if not is_admin(query.from_user.id):
        await query.answer("دسترسی فقط برای ادمین ربات است.", show_alert=True)
        return
    await query.answer()

    channel_list = mm.channels()
    buttons = []
    for index, item in enumerate(channel_list):
        name = str(item.get("name") or item["chat_id"])
        invite = (item.get("invite_link") or "").strip()
        chat_id = str(item.get("chat_id") or "").strip()
        if invite:
            button = InlineKeyboardButton(f"📢 {name[:58]}", url=invite)
        elif chat_id.startswith("@"):
            button = InlineKeyboardButton(f"📢 {name[:58]}", url=f"https://t.me/{chat_id[1:]}")
        else:
            button = InlineKeyboardButton(
                f"📢 {name[:58]}", callback_data=f"{mm.CHANNEL_INFO_CALLBACK}:{index}"
            )
        buttons.append([button])  # one channel button per row
    buttons.append([InlineKeyboardButton("🔙 بازگشت", callback_data="admin_channels_back")])

    text = "📋 <b>لیست چنلهای عضویت اجباری</b>"
    if not channel_list:
        text += "\n\nهیچ چنلی تنظیم نشده است."
    await query.edit_message_text(
        text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(buttons)
    )


def _grant_markup(chat_id: int, *, warning: bool = False) -> InlineKeyboardMarkup:
    button = (
        # Bot API has no yellow style (only primary/success/danger), so the
        # yellow state is shown with the 🟡 emoji and the default button style.
        InlineKeyboardButton(
            "🟡 شما مالک نیستید",
            callback_data=f"admin_grant:{chat_id}",
        )
        if warning
        else InlineKeyboardButton(
            "ربات را مدیر کنید", callback_data=f"admin_grant:{chat_id}"
        )
    )
    return InlineKeyboardMarkup([[button]])


async def restore_grant_button(bot, chat_id: int, message_id: int, target_chat_id: int) -> None:
    await asyncio.sleep(2)
    try:
        await bot.edit_message_reply_markup(
            chat_id=chat_id, message_id=message_id,
            reply_markup=_grant_markup(target_chat_id),
        )
    except Exception as exc:  # message gone / already promoted
        logger.debug("Could not restore grant button: %s", exc)


async def admin_grant_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Owner: open Telegram's legitimate admin-grant flow. Others: yellow 2s."""
    query = update.callback_query
    try:
        target_chat_id = int((query.data or "").split(":")[-1])
    except (TypeError, ValueError):
        await query.answer("چت پیدا نشد.", show_alert=True)
        return

    is_owner = False
    try:
        member = await context.bot.get_chat_member(target_chat_id, query.from_user.id)
        is_owner = str(member.status) == "creator"
    except Exception as exc:
        logger.debug("Grant ownership check failed: %s", exc)

    if not is_owner:
        await query.answer()
        try:
            await query.edit_message_reply_markup(
                reply_markup=_grant_markup(target_chat_id, warning=True)
            )
        except Exception as exc:
            logger.debug("Could not show warning button: %s", exc)
        asyncio.create_task(restore_grant_button(
            context.bot, query.message.chat_id, query.message.message_id, target_chat_id
        ))
        return

    # Official Telegram 'promote to admin' deep link (?startgroup&admin=...
    # / ?startchannel&admin=...). It opens Telegram's own rights-confirmation
    # window; the context is already stored in chat_placements, no payload.
    placement = db.get_placement(target_chat_id) or {}
    bot_username = (context.bot.username or settings.bot_username()).lstrip("@")
    chat_type = placement.get("chat_type") or "group"
    if chat_type == "channel":
        rights = (
            "manage_chat+post_messages+edit_messages+delete_messages+invite_users"
        )
        param = "startchannel"
    else:
        rights = (
            "manage_chat+delete_messages+restrict_members+invite_users"
            "+pin_messages+manage_topics+manage_video_chats+promote_members"
        )
        param = "startgroup"
    url = f"https://t.me/{bot_username}?{param}&admin={rights}"
    await query.answer(
        "پنجرهٔ اعطای دسترسی ادمین تلگرام باز میشود؛ حقوق موردنیاز را تأیید کنید.",
        show_alert=True,
    )
    try:
        await context.bot.send_message(
            chat_id=query.from_user.id,
            text=(
                "🔐 <b>مدیریت ربات</b>\n\n"
                "برای اعطای دسترسی ادمین، روی دکمهٔ زیر بزنید و در تنظیمات چت، "
                "ربات را بهعنوان ادمین اضافه کنید."
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[
                InlineKeyboardButton("ارتقا به ادمین ربات", url=url),
            ]]),
        )
    except Exception as exc:
        logger.debug("Could not send grant instructions: %s", exc)


async def admin_help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Admin guide, shown by editing the same message (with a back button)."""
    query = update.callback_query
    if not is_admin(query.from_user.id):
        await query.answer("دسترسی فقط برای ادمین ربات است.", show_alert=True)
        return
    await query.answer()
    await query.edit_message_text(
        HELP_TEXT,
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("🔙 بازگشت", callback_data="admin_channels_back")]
        ]),
    )


async def admin_channels_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Return to the previous admin menu inside the very same message."""
    query = update.callback_query
    if not is_admin(query.from_user.id):
        await query.answer("دسترسی فقط برای ادمین ربات است.", show_alert=True)
        return
    await query.answer()
    row = db.get_user(query.from_user.id) or {}
    await query.edit_message_text(
        admin_start_text(query.from_user.first_name),
        parse_mode=ParseMode.HTML,
        reply_markup=admin_keyboard(context.bot.username, row.get("ref_code", "")),
    )


async def channel_info_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    try:
        index = int((query.data or "").split(":")[-1])
        item = mm.channels()[index]
        text = f"{item.get('name')}\n<code>{html.escape(item['chat_id'])}</code>"
        if item.get("invite_link"):
            text += f"\n{html.escape(item['invite_link'])}"
        await query.answer(text, show_alert=True)
    except (ValueError, IndexError, KeyError):
        await query.answer("چنل پیدا نشد.", show_alert=True)


async def check_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    user = query.from_user

    if not channel_id():
        await query.answer("⚠️ چنل هنوز توسط ادمین تنظیم نشده است.", show_alert=False)
        return

    status = await check_membership(context.bot, user.id)
    if not status:
        await query.answer("❌ عضو چنل نشده اید", show_alert=False)
        return

    await query.answer()
    newly = db.confirm_referral(user.id)
    if newly:
        await notify_referrer(context, user.id)

    row = get_or_create_user(user)
    code = row["ref_code"]
    await query.edit_message_text(
        "🎉 <b>عضویت موفق!</b>\n"
        "دعوت‌کننده‌ات امتیاز گرفت.\n\n"
        + stats_text(user.id, context.bot.username, code),
        parse_mode=ParseMode.HTML,
        reply_markup=success_keyboard(context.bot.username, code),
    )

    asyncio.create_task(
        restore_check_button(
            context.bot, query.message.chat_id, query.message.message_id, code
        )
    )


async def check_ok_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """جلوگیری از خطا هنگام فشردن دکمهٔ آبی «عضویت موفق»."""
    await update.callback_query.answer()


async def open_webapp_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Fallback when neither a WebApp URL nor a bot username is available."""
    await update.callback_query.answer(
        "🌐 وباپ هنوز تنظیم نشده است. ادمین باید WEBAPP_URL را تنظیم کند.",
        show_alert=True,
    )


async def stats_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    user = query.from_user
    row = get_or_create_user(user)
    await query.edit_message_text(
        stats_text(user.id, context.bot.username, row["ref_code"]),
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(context.bot.username, row["ref_code"]),
    )


async def claim_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Hand out one config when the member has earned it, then refresh the panel."""
    query = update.callback_query
    user = query.from_user
    get_or_create_user(user)
    result = db.claim_config(user.id)

    if result.get("ok"):
        await query.answer("🎉 کانفیگ شما آماده شد")
        try:
            await context.bot.send_message(
                chat_id=user.id,
                text=config_message(result),
                parse_mode=ParseMode.HTML,
            )
        except Exception as exc:  # noqa: BLE001 - the panel must still refresh
            logger.warning("Could not deliver config to %s: %s", user.id, exc)
    else:
        reason = result.get("reason")
        alert = REASON_TEXT.get(reason, "دریافت کانفیگ ممکن نیست.")
        if reason == "insufficient":
            alert = REASON_TEXT["insufficient"] + f" ({result.get('remaining')} امتیاز دیگر لازم داری)"
        await query.answer(alert[:190], show_alert=True)

    state = db.reward_state(user.id)
    try:
        await query.edit_message_text(
            reward_text(user.id),
            parse_mode=ParseMode.HTML,
            reply_markup=reward_keyboard(state),
        )
    except Exception as exc:  # noqa: BLE001 - unchanged text is harmless
        logger.debug("Could not refresh reward panel: %s", exc)


async def top_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    await query.edit_message_text(top_text(), parse_mode=ParseMode.HTML)


# --------------------------------------------------------------------------- #
# Private-channel join requests + errors
# --------------------------------------------------------------------------- #
async def join_request(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Auto-approve private-channel join requests; referral waits for the gate."""
    req = update.chat_join_request
    user = req.from_user
    try:
        await context.bot.approve_chat_join_request(chat_id=req.chat.id, user_id=user.id)
    except Exception as exc:
        logger.warning("Could not approve join request from %s: %s", user.id, exc)

    get_or_create_user(user)

    try:
        await context.bot.send_message(
            chat_id=user.id,
            text=(
                "✅ درخواست عضویتت در چنل تایید شد.\n"
                "برای تکمیل ثبتنام و فعالسازی ربات، دکمهٔ «تایید عضویت» "
                "را در ربات بزن."
            ),
        )
    except Exception as exc:
        logger.debug("Could not welcome user %s: %s", user.id, exc)


# --------------------------------------------------------------------------- #
# Group / channel lifecycle: bot added, promoted, and new members
# --------------------------------------------------------------------------- #
BOT_ADDED_TEXT = "ربات با موفقیت اضافه شد"
BOT_ADMIN_TEXT = "ربات با موفقیت ادمین شد"
ABOUT_TEXT = (
    "<b>درباره ربات:</b>\n"
    "ربات دعوت، عضویت و اعتبارسنجی امن کاربران را مدیریت میکند. "
    "پس از عضویت در چنلها و تایید، امتیاز دعوت ثبت میشود."
)


def _promotion_url(chat_id: int, chat_type: str, bot_username: str = "",
                   chat_username: str = "") -> str:
    """Link to *this* chat's admin page, or a promote deep link as fallback."""
    chat_username = (chat_username or "").lstrip("@")
    if chat_username:
        return f"https://t.me/{chat_username}"
    username = (bot_username or settings.bot_username()).lstrip("@")
    if not username:
        return ""
    param = "startchannel" if chat_type == "channel" else "startgroup"
    return f"https://t.me/{username}?{param}=promote_{chat_id}"


async def my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Track bot addition/promotion and keep one message editable for both."""
    info = update.my_chat_member
    chat = info.chat
    actor = info.from_user
    # python-telegram-bot exposes statuses on the ChatMember objects, not on
    # ChatMemberUpdated itself (old_status/new_status do not exist).
    old_member = getattr(info, "old_chat_member", None)
    new_member = getattr(info, "new_chat_member", None)
    old = str(getattr(old_member, "status", getattr(info, "old_status", "")))
    new = str(getattr(new_member, "status", getattr(info, "new_status", "")))
    admin_states = {"administrator", "creator"}

    if new in admin_states:
        if old not in admin_states:
            placed = db.get_placement(chat.id)
            message_id = placed.get("message_id") if placed else None
            edited = False
            if message_id:
                try:
                    await context.bot.edit_message_text(
                        chat_id=chat.id, message_id=message_id, text=BOT_ADMIN_TEXT
                    )
                    edited = True
                except Exception as exc:  # message deleted / no permission
                    logger.debug("Could not edit promotion message: %s", exc)
            if not edited:
                try:
                    await context.bot.send_message(chat_id=chat.id, text=BOT_ADMIN_TEXT)
                except Exception as exc:  # 429 / no permission -> retry with backoff
                    logger.debug("Could not send admin notice: %s", exc)
                    db.queue_retry("admin_notice", {"chat_id": chat.id})
            db.mark_promoted(chat.id)
            db.clear_placement_message(chat.id)
            rt.publish("bot_promoted", {"chat_id": chat.id, "by": actor.id})
        return

    if new in ("member", "restricted") and old in ("left", "kicked"):
        is_owner = False
        try:
            member = await context.bot.get_chat_member(chat.id, actor.id)
            is_owner = str(member.status) == "creator"
        except Exception as exc:  # bot may not be able to inspect the adder yet
            logger.debug("Owner check failed for %s: %s", actor.id, exc)
        get_or_create_user(actor)
        ref_code = ""
        if is_owner:
            owner_row = db.get_user(actor.id) or {}
            ref_code = owner_row.get("ref_code", "")
        privileges = getattr(info, "new_chat_member", None)
        can_invite = bool(getattr(privileges, "can_invite_users", False))
        can_send = bool(getattr(privileges, "can_send_messages", False))
        # A callback button lets us enforce ownership on every click and show
        # the yellow "not owner" state without sending an extra message.
        markup = InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "ربات را مدیر کنید", callback_data=f"admin_grant:{chat.id}"
            ),
        ]])
        try:
            sent = await context.bot.send_message(
                chat_id=chat.id, text=BOT_ADDED_TEXT, reply_markup=markup
            )
            message_id = sent.message_id
        except Exception as exc:
            logger.debug("Could not send add notice: %s", exc)
            message_id = None
            db.queue_retry("added_notice", {"chat_id": chat.id, "by": actor.id})
        db.record_placement(
            chat.id, chat.type, actor.id, is_owner, message_id,
            title=getattr(chat, "title", "") or "",
            chat_username=getattr(chat, "username", "") or "",
            can_invite_users=can_invite, can_send_messages=can_send,
            owner_ref_code=ref_code,
        )
        db.audit(actor.id, "bot_added", str(chat.id))
        rt.publish("bot_added", {
            "chat_id": chat.id, "added_by": actor.id, "owner": is_owner,
        })
        return

    if new in ("left", "kicked"):
        db.clear_placement_message(chat.id)
        rt.publish("bot_removed", {"chat_id": chat.id, "by": actor.id})


async def owner_changed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A new creator changes the referral used in future welcome messages."""
    info = update.chat_member
    new = str(getattr(getattr(info, "new_chat_member", None), "status",
                      getattr(info, "new_status", "")))
    old = str(getattr(getattr(info, "old_chat_member", None), "status",
                      getattr(info, "old_status", "")))
    if new != "creator" or old == "creator":
        return
    user = info.from_user
    row = services.get_or_create_user(user)
    db.update_chat_owner(info.chat.id, user.id, row.get("ref_code", ""))
    db.audit(user.id, "owner_changed", str(info.chat.id))
    rt.publish("chat_owner_changed", {"chat_id": info.chat.id, "owner_id": user.id})


async def new_chat_members(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Welcome new members; attribute them to the chat owner when applicable."""
    message = update.message
    chat = message.chat
    placement = db.get_placement(chat.id)
    username = (context.bot.username or settings.bot_username()).lstrip("@")
    # The person who added the bot is never welcomed as a new member.
    skip_ids = {placement["added_by"]} if placement else set()

    for member in message.new_chat_members:
        if getattr(member, "is_bot", False) or member.id in skip_ids:
            continue
        if db.has_welcome(chat.id, member.id):
            continue

        owner = None
        if placement and placement.get("adder_is_owner"):
            stored_code = placement.get("referral_code_owner") or ""
            owner_id = placement.get("owner_telegram_id") or placement["added_by"]
            owner = db.get_user(owner_id)
            if owner and stored_code:
                owner = {**owner, "ref_code": stored_code}
            # Ownership may have changed since the bot was added.
            try:
                current = await context.bot.get_chat_member(chat.id, owner_id)
                if str(current.status) != "creator":
                    owner = None
            except Exception:
                pass

        code = owner.get("ref_code") if owner else ""
        url = (
            f"https://t.me/{username}?start=ref_{code}"
            if code and username
            else f"https://t.me/{username}" if username else ""
        )
        markup = InlineKeyboardMarkup([[
            InlineKeyboardButton("رفتن به ربات", url=url),
        ]]) if url else None

        display = getattr(member, "first_name", None) or getattr(member, "username", None) or f"کاربر {member.id}"
        name = html.escape(display)
        text = f"🎉 خوش آمدید {name}!\n\n{html.escape(services.welcome_text())}"
        try:
            sent = await message.reply_text(
                text, parse_mode=ParseMode.HTML, reply_markup=markup
            )
        except Exception as exc:
            logger.debug("Could not welcome %s in chat %s: %s", member.id, chat.id, exc)
            db.queue_retry("welcome", {"chat_id": chat.id, "user_id": member.id})
            continue
        db.log_welcome(chat.id, member.id, sent.message_id)
        get_or_create_user(member)

        if owner:
            services.set_pending_referrer(member.id, f"ref_{code}")
        rt.publish("group_new_member", {
            "chat_id": chat.id,
            "user_id": member.id,
            "owner_ref": owner["user_id"] if owner else None,
        })


async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Exception while handling an update:", exc_info=context.error)

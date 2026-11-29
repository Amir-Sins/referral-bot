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
    row = db.get_user(user.id)
    if row:
        db.touch_user(
            user.id,
            getattr(user, "username", None),
            getattr(user, "first_name", None),
        )
        return db.get_user(user.id)
    db.create_user(
        user_id=user.id,
        username=getattr(user, "username", None),
        first_name=getattr(user, "first_name", None) or str(user.id),
        ref_code=make_ref_code(),
    )
    return db.get_user(user.id)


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
        return InlineKeyboardButton(
            label,
            web_app=WebAppInfo(url=webapp_url(code)),
            style=KeyboardButtonStyle.PRIMARY,
        )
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
    share_url = (
        "https://t.me/share/url?url="
        + quote(ref_link(bot_username, code), safe="")
        + "&text="
        + quote("🎉 به چنل ما بپیوندید", safe="")
    )
    # ردیف اول: دکمهٔ اشتراک در کنار دکمهٔ باز کردن وباپ (همیشه نمایش داده میشود).
    buttons = [[
        InlineKeyboardButton("📤 اشتراک لینک دعوت", url=share_url),
        webapp_button(code, bot_username),
    ]]

    if channel_id():
        row = []
        if invite_link():
            row.append(InlineKeyboardButton("🌐 عضو شدن در چنل", url=invite_link()))
        if show_check:
            row.append(InlineKeyboardButton("✅ بررسی عضویت", callback_data="check"))
        if row:
            buttons.append(row)

    buttons.append([InlineKeyboardButton("🎁 دریافت کانفیگ", callback_data="claim")])

    buttons.append([
        InlineKeyboardButton("📊 آمار من", callback_data="stats"),
        InlineKeyboardButton("🏆 برترین‌ها", callback_data="top"),
    ])
    return InlineKeyboardMarkup(buttons)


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
    state = state or {}
    row = []
    if state.get("can_claim", True):
        row.append(InlineKeyboardButton("🎁 دریافت کانفیگ", callback_data="claim"))
    row.append(webapp_button())
    return InlineKeyboardMarkup([row]) if row else None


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
    "لینک اختصاصی‌ات رو به دوستانت بده. اون‌ها با زدن لینک وارد ربات می‌شوند. "
    "وقتی عضو چنل شدند و دکمه «بررسی عضویت» را زدند (یا در چنل خصوصی درخواست‌شان "
    "خودکار تایید شد)، دعوتشان برای تو تایید و امتیازت ثبت می‌شود. "
    "هر چند امتیاز یک کانفیگ VPN می‌گیری."
)


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    row = get_or_create_user(user)

    ref_code = context.args[0] if context.args else None
    referrer = None
    if ref_code:
        candidate = db.get_user_by_ref_code(ref_code)
        if candidate and candidate["user_id"] != user.id:
            referrer = candidate

    if referrer and not db.get_referral(user.id):
        if db.set_referrer(user.id, referrer["user_id"]):
            db.add_referral(referrer["user_id"], user.id)

    link = ref_link(context.bot.username, row["ref_code"])
    text = (
        f"👋 سلام {user.first_name or 'دوست من'}!\n\n"
        "به ربات دعوت ما خوش آمدید 🎉\n\n"
        "<b>نحوه کار:</b>\n"
        "1️⃣ لینک اختصاصی‌ات رو با دوستانت به اشتراک بذار.\n"
        "2️⃣ اون‌ها از طریق لینک تو وارد ربات بشن.\n"
        "3️⃣ بعد از عضو شدن در چنل، دعوت تو تایید و امتیازت ثبت میشه.\n"
        "4️⃣ با امتیازهات کانفیگ VPN بگیر (/config).\n\n"
        f"🔗 <b>لینک دعوت تو:</b>\n<code>{link}</code>"
    )
    await update.message.reply_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(context.bot.username, row["ref_code"]),
    )


async def app_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Open the web dashboard as a Telegram Mini App."""
    user = update.effective_user
    row = get_or_create_user(user)
    await update.message.reply_text(
        "📱 <b>داشبورد تو</b>\n\nلینک دعوت، آمار، برترینها و پنل مدیریت در وباپ.",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[webapp_button(row["ref_code"])]]),
    )


async def invite_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    row = get_or_create_user(user)
    await update.message.reply_text(
        stats_text(user.id, context.bot.username, row["ref_code"]),
        parse_mode=ParseMode.HTML,
        reply_markup=main_keyboard(context.bot.username, row["ref_code"]),
    )


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    row = get_or_create_user(user)
    await update.message.reply_text(
        stats_text(user.id, context.bot.username, row["ref_code"]),
        parse_mode=ParseMode.HTML,
    )


async def top_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(top_text(), parse_mode=ParseMode.HTML)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(HELP_TEXT, parse_mode=ParseMode.HTML)


async def channel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    link = invite_link()
    await update.message.reply_text(
        f"🌐 لینک عضویت در چنل:\n{link}" if link else "⚠️ لینک چنل هنوز تنظیم نشده است."
    )


async def config_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Show the member's points and hand out a config when they can afford it."""
    user = update.effective_user
    get_or_create_user(user)
    state = db.reward_state(user.id)
    await update.message.reply_text(
        reward_text(user.id),
        parse_mode=ParseMode.HTML,
        reply_markup=reward_keyboard(state),
    )


async def myconfigs_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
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
    """Auto-approve join requests and credit the referrer (private channels)."""
    req = update.chat_join_request
    user = req.from_user
    try:
        await context.bot.approve_chat_join_request(chat_id=req.chat.id, user_id=user.id)
    except Exception as exc:
        logger.warning("Could not approve join request from %s: %s", user.id, exc)

    if db.get_user(user.id) and db.confirm_referral(user.id):
        await notify_referrer(context, user.id)

    try:
        await context.bot.send_message(
            chat_id=user.id,
            text="✅ درخواست عضویتت در چنل تایید شد. خوش آمدید!",
        )
    except Exception as exc:
        logger.debug("Could not welcome user %s: %s", user.id, exc)


async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    logger.exception("Exception while handling an update:", exc_info=context.error)

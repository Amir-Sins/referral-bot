"""Environment based configuration for the referral bot and web app."""
from __future__ import annotations

import json
import os

from dotenv import load_dotenv

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

# @channel_username for public channels, -100xxxxxxxxxx for private ones.
CHANNEL_ID = os.getenv("CHANNEL_ID", "").strip()

# Invite link shown to users (mandatory for private channels).
CHANNEL_INVITE_LINK = os.getenv("CHANNEL_INVITE_LINK", "").strip()

ADMIN_IDS = {
    int(x.strip())
    for x in os.getenv("ADMIN_IDS", "").split(",")
    if x.strip().lstrip("-").isdigit()
}

try:
    REWARD_THRESHOLD = max(1, int(os.getenv("REWARD_THRESHOLD", "5")))
except ValueError:
    REWARD_THRESHOLD = 5

DB_PATH = os.getenv("DB_PATH", "data/bot.db").strip() or "data/bot.db"

# When set, every process (bot + web app) talks to the same PostgreSQL server.
# Without it the app falls back to local SQLite only for development/tests.
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()


def _parse_channels() -> list[dict]:
    """Channels a member must join, in the order shown on the inline buttons.

    ``CHANNELS_JSON`` is a JSON list of ``{"chat_id", "name", "invite_link"}``.
    The legacy single-channel environment variables are kept as a fallback so
    older deployments keep working until the admin panel saves a new list.
    """
    raw = os.getenv("CHANNELS_JSON", "").strip()
    # Tolerate common .env mistakes such as
    # CHANNELS_JSON=CHANNELS_JSON='[{...}]' or quotes around the whole value.
    if raw.lower().startswith("channels_json="):
        raw = raw.split("=", 1)[1].strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        raw = raw[1:-1].strip()

    channels: list[dict] = []
    if raw:
        try:
            data = json.loads(raw)
        except (TypeError, ValueError, json.JSONDecodeError):
            data = []
        if isinstance(data, dict):
            data = [data]
        if isinstance(data, list):
            for index, item in enumerate(data):
                if not isinstance(item, dict):
                    continue
                chat_id = str(
                    item.get("chat_id") or item.get("id") or item.get("username") or ""
                ).strip()
                if not chat_id:
                    continue
                channels.append(
                    {
                        "chat_id": chat_id,
                        "name": str(item.get("name") or item.get("title") or chat_id).strip(),
                        "invite_link": str(
                            item.get("invite_link") or item.get("invite")
                            or item.get("url") or item.get("link") or ""
                        ).strip(),
                        "position": int(item.get("position", index) or index),
                    }
                )
    legacy_id = os.getenv("CHANNEL_ID", "").strip()
    if not channels and legacy_id:
        channels = [
            {
                "chat_id": legacy_id,
                "name": "چنل اصلی",
                "invite_link": os.getenv("CHANNEL_INVITE_LINK", "").strip(),
                "position": 0,
            }
        ]
    return channels


# Default channel list. The admin panel can overwrite it in the database.
CHANNELS = _parse_channels()


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


# Public https URL the Telegram WebApp button points to.
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
WEB_HOST = os.getenv("WEB_HOST", "0.0.0.0").strip() or "0.0.0.0"
WEB_PORT = int(os.getenv("WEB_PORT", "3000") or 3000)

# Telegram signs initData with the bot token; anything older is refused.
INIT_DATA_MAX_AGE = max(60, int(os.getenv("INIT_DATA_MAX_AGE", "300") or 300))

# Hosts allowed to serve the API (comma separated). Empty disables the check.
TRUSTED_HOSTS = [
    host.strip()
    for host in os.getenv("TRUSTED_HOSTS", "").split(",")
    if host.strip()
]

# Interactive API docs are useful in development and an attack surface in
# production, so they are off unless asked for.
API_DOCS = _flag("API_DOCS", False)

RUN_BOT = _flag("RUN_BOT", True) and bool(BOT_TOKEN)

# VPN reward strategy: points per config, anti-abuse daily cap, first-config trial.
try:
    CONFIG_POINTS_COST = max(1, int(os.getenv("CONFIG_POINTS_COST", "3")))
except ValueError:
    CONFIG_POINTS_COST = 3
try:
    CONFIGS_PER_DAY = max(1, int(os.getenv("CONFIGS_PER_DAY", "1")))
except ValueError:
    CONFIGS_PER_DAY = 1
CONFIG_TRIAL = _flag("CONFIG_TRIAL", True)

BOT_USERNAME = os.getenv("BOT_USERNAME", "").strip().lstrip("@")


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def deployment_problems() -> list[str]:
    """Configuration mistakes that must be fixed before going live."""
    problems = []
    # A host mismatch makes every /api/* call fail with 400, which looks like
    # a stuck Telegram login in the browser.
    if WEBAPP_URL.startswith("https://") and TRUSTED_HOSTS:
        from urllib.parse import urlparse

        host = urlparse(WEBAPP_URL).hostname or ""
        if host and host not in TRUSTED_HOSTS:
            problems.append(
                f"TRUSTED_HOSTS شامل میزبان WEBAPP_URL ({host}) نیست؛ "
                "تمام درخواستهای API با خطای 400 رد میشوند."
            )
    if not BOT_TOKEN:
        problems.append("BOT_TOKEN خالی است؛ ورود از داخل تلگرام کار نمی‌کند.")
    elif ":" not in BOT_TOKEN:
        problems.append("BOT_TOKEN معتبر نیست (قالب درست: 123456789:AA...).")
    if not WEBAPP_URL:
        problems.append("WEBAPP_URL تنظیم نشده؛ دکمه وب‌اپ ربات غیرفعال می‌ماند.")
    elif not WEBAPP_URL.startswith("https://"):
        problems.append("WEBAPP_URL باید با https شروع شود؛ تلگرام آدرس http را باز نمی‌کند.")
    if not ADMIN_IDS:
        problems.append("ADMIN_IDS خالی است؛ هیچ‌کس به پنل مدیریت دسترسی ندارد.")
    if not CHANNELS:
        problems.append(
            "هیچ چنلی تنظیم نشده (CHANNELS_JSON یا CHANNEL_ID)؛ تایید عضویت ممکن نیست."
        )
    if not DATABASE_URL:
        problems.append(
            "DATABASE_URL (PostgreSQL) تنظیم نشده؛ ربات و وباپ دیتابیس مشترک ندارند "
            "(بدون آن فقط SQLite محلی برای توسعه استفاده میشود)."
        )
    return problems

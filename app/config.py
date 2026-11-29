"""Environment based configuration for the referral bot and web app."""
from __future__ import annotations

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
INIT_DATA_MAX_AGE = max(300, int(os.getenv("INIT_DATA_MAX_AGE", str(24 * 3600)) or 86400))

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
    if not CHANNEL_ID:
        problems.append("CHANNEL_ID تنظیم نشده؛ تایید عضویت ممکن نیست.")
    return problems

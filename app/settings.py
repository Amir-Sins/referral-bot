"""Runtime settings: database values override environment defaults."""
from __future__ import annotations

from . import config
from . import database as db


def channel_id() -> str:
    return db.get_setting("channel_id", config.CHANNEL_ID) or ""


def invite_link() -> str:
    return db.get_setting("channel_invite_link", config.CHANNEL_INVITE_LINK) or ""


def bot_username() -> str:
    return (db.get_setting("bot_username", config.BOT_USERNAME) or "").lstrip("@")


def channels() -> list[dict]:
    """Channels to join: admin panel values first, ENV defaults as fallback."""
    stored = db.list_channels()
    if stored:
        return stored
    return [
        {
            "chat_id": item["chat_id"],
            "name": item["name"],
            "invite_link": item.get("invite_link") or "",
            "position": item.get("position", index),
        }
        for index, item in enumerate(config.CHANNELS)
    ]


def reward_threshold() -> int:
    try:
        return max(1, int(db.get_setting("reward_threshold", config.REWARD_THRESHOLD)))
    except (TypeError, ValueError):
        return config.REWARD_THRESHOLD


def config_cost() -> int:
    """Points a member must collect before a config is handed out."""
    try:
        return max(0, int(db.get_setting("config_cost", config.CONFIG_POINTS_COST)))
    except (TypeError, ValueError):
        return config.CONFIG_POINTS_COST


def configs_per_day() -> int:
    try:
        return max(1, int(db.get_setting("configs_per_day", config.CONFIGS_PER_DAY)))
    except (TypeError, ValueError):
        return config.CONFIGS_PER_DAY


def trial_enabled() -> bool:
    raw = db.get_setting("config_trial", None)
    if raw is None:
        return config.CONFIG_TRIAL
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


def welcome_text() -> str:
    return db.get_setting("group_welcome_text", "") or (
        "درباره ربات: ربات دعوت و عضویت با اعتبارسنجی امن"
    )


def update_welcome_text(text: str) -> None:
    db.set_setting("group_welcome_text", text.strip()[:2000])


def ref_link(code: str) -> str:
    username = bot_username()
    if not username:
        return ""
    return f"https://t.me/{username}?start={code}"


def update(channel: str | None = None, invite: str | None = None,
           threshold: int | None = None, cost: int | None = None,
           per_day: int | None = None, trial: bool | None = None) -> None:
    if channel is not None:
        db.set_setting("channel_id", channel.strip())
    if invite is not None:
        db.set_setting("channel_invite_link", invite.strip())
    if threshold is not None:
        db.set_setting("reward_threshold", str(max(1, threshold)))
    if cost is not None:
        db.set_setting("config_cost", str(max(1, cost)))
    if per_day is not None:
        db.set_setting("configs_per_day", str(max(1, per_day)))
    if trial is not None:
        db.set_setting("config_trial", "1" if trial else "0")

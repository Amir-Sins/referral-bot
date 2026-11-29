"""Telegram WebApp ``initData`` validation.

Every API request carries Telegram's signed payload; there is no cookie
session and no password, so a stolen browser profile cannot impersonate a
member.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from typing import Optional
from urllib.parse import unquote, unquote_plus

from .. import config

logger = logging.getLogger(__name__)
MAX_CLOCK_SKEW = 60

# ``hash`` is the signature itself, so it never signs itself. Every other field
# does take part — including ``signature``, which Bot API 8 added for Ed25519
# third-party checks. Dropping ``signature`` changes the signed string and
# makes every current Telegram client fail the HMAC.
UNSIGNED_FIELDS = frozenset({"hash"})


def _decode_pairs(init_data: str, *, plus_is_space: bool) -> dict[str, str]:
    """Split ``initData`` into decoded fields.

    Telegram percent-encodes the values, but some clients send the Base64
    ``signature`` with a literal ``+``. Both interpretations are tried instead
    of silently turning that ``+`` into a space and breaking the HMAC.
    """
    decode = unquote_plus if plus_is_space else unquote
    fields: dict[str, str] = {}
    for chunk in init_data.split("&"):
        if not chunk:
            continue
        key, _, value = chunk.partition("=")
        if not key:
            raise ValueError("initData field without a name")
        fields[decode(key)] = decode(value)
    return fields


def _check_string(fields: dict[str, str]) -> str:
    return "\n".join(
        f"{key}={value}"
        for key, value in sorted(fields.items())
        if key not in UNSIGNED_FIELDS
    )


def _signature_matches(secret: bytes, init_data: str, received_hash: str, *,
                       plus_is_space: bool) -> Optional[dict[str, str]]:
    try:
        fields = _decode_pairs(init_data, plus_is_space=plus_is_space)
    except ValueError:
        return None
    expected = hmac.new(secret, _check_string(fields).encode(), hashlib.sha256).hexdigest()
    return fields if hmac.compare_digest(expected, received_hash) else None


def verify_init_data(init_data: str, bot_token: Optional[str] = None) -> Optional[dict]:
    """Validate ``initData`` per Telegram docs. Returns its fields or None."""
    token = bot_token if bot_token is not None else config.BOT_TOKEN
    if not token:
        logger.warning("BOT_TOKEN تنظیم نشده؛ ورود با تلگرام ممکن نیست")
        return None
    if not init_data or len(init_data) > 8192:
        return None

    try:
        # ``hash`` is hex, so the ``+`` interpretation does not matter here.
        received_hash = (_decode_pairs(init_data, plus_is_space=True).get("hash") or "").strip().lower()
    except ValueError:
        return None
    if not received_hash:
        logger.warning("initData بدون hash دریافت شد")
        return None

    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    pairs = None
    for plus_is_space in (True, False):
        pairs = _signature_matches(secret, init_data, received_hash,
                                   plus_is_space=plus_is_space)
        if pairs is not None:
            break
    if pairs is None:
        # The most common cause is a rotated BOT_TOKEN that was updated on the
        # bot host but not on the web host (both must use the very same token).
        logger.warning(
            "امضای initData نامعتبر است — BOT_TOKEN سرور وب ممکن است با توکن ربات فعلی متفاوت باشد"
        )
        return None

    auth_date = _auth_date(pairs.get("auth_date"))
    if auth_date is None:
        logger.warning("auth_date در initData نامعتبر است")
        return None
    now = time.time()
    if auth_date > now + MAX_CLOCK_SKEW or now - auth_date > config.INIT_DATA_MAX_AGE:
        logger.warning("initData منقضی شده است (auth_date=%s)", auth_date)
        return None

    user = None
    if "user" in pairs:
        try:
            user = json.loads(pairs["user"])
        except json.JSONDecodeError:
            logger.warning("فیلد user در initData JSON نامعتبر است")
            return None
        if not isinstance(user, dict) or not isinstance(user.get("id"), int):
            logger.warning("فیلد user در initData فاقد شناسه عددی است")
            return None
    return {"user": user, "auth_date": auth_date, "raw": pairs}


def _auth_date(raw: Optional[str]) -> Optional[int]:
    try:
        value = int(raw or "")
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None

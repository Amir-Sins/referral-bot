"""Shared business-logic layer.

Both the Telegram bot and the FastAPI web app call these functions. No
referral, membership or reward rule is implemented in a handler: the single
source of truth is the database behind this layer.
"""
from __future__ import annotations

import logging
from typing import Optional

from . import database as db
from . import realtime

logger = logging.getLogger(__name__)

MAX_REFERRAL_DEPTH = 10


def get_or_create_user(user) -> dict:
    row = db.get_user(user.id)
    if row:
        db.touch_user(user.id, getattr(user, "username", None),
                      getattr(user, "first_name", None))
        return db.get_user(user.id)
    db.create_user(
        user_id=user.id,
        username=getattr(user, "username", None),
        first_name=getattr(user, "first_name", None) or str(user.id),
        ref_code=__import__("secrets").token_urlsafe(9),
    )
    return db.get_user(user.id)


def set_pending_referrer(user_id: int, ref_code: str) -> bool:
    """First-touch attribution only; never overwrites an existing referrer."""
    if not ref_code:
        return False
    code = ref_code[4:] if ref_code.startswith("ref_") else ref_code
    candidate = db.get_user_by_ref_code(code)
    if not candidate:
        return False
    referrer_id = candidate["user_id"]
    if referrer_id == user_id:  # self-referral
        return False
    if candidate.get("is_blocked"):
        return False
    current = db.get_user(user_id)
    if current and (current.get("referrer_id") or current.get("verified_at")):
        return False
    db.set_pending_referrer(user_id, referrer_id)
    return True


def _has_referral_loop(user_id: int, referrer_id: int) -> bool:
    seen = set()
    current = referrer_id
    for _ in range(MAX_REFERRAL_DEPTH):
        if current == user_id:
            return True
        if not current or current in seen:
            return False
        seen.add(current)
        row = db.get_user(int(current))
        if not row:
            return False
        current = row.get("referrer_id")
    return False


def confirm_membership(user_id: int, results: list[tuple[str, bool]],
                       idempotency_key: str | None = None) -> dict:
    """Record server-side checks, validate state and credit the first referral."""
    if idempotency_key and not db.claim_idempotency_key(idempotency_key):
        return {"ok": True, "duplicate": True, "referrer": None}
    for chat_id, joined in results:
        db.record_membership_check(user_id, chat_id, joined)
    if not results or not all(joined for _, joined in results):
        db.set_user_state(user_id, "pending")
        return {"ok": False, "referrer": None}

    db.set_user_state(user_id, "validated")
    current = db.get_user(user_id)
    pending = current.get("pending_referrer_id") if current else None
    if pending and _has_referral_loop(user_id, int(pending)):
        logger.warning("Referral loop rejected for user %s", user_id)
        db.set_pending_referrer(user_id, None)
        pending = None

    result = db.register_referral(user_id)
    if result and result.get("referrer"):
        db.set_user_state(user_id, "credited")
        realtime.publish(
            "referral_confirmed",
            {"referrer_id": result["referrer"]["user_id"], "referred_id": user_id},
        )
    return {"ok": True, "referrer": result.get("referrer") if result else None,
            "referred_name": result.get("referred_name") if result else None}


def claim_config(user_id: int, idempotency_key: str | None = None) -> dict:
    if idempotency_key and not db.claim_idempotency_key(idempotency_key):
        state = db.reward_state(user_id)
        return {"ok": False, "reason": "duplicate", "state": state}
    result = db.claim_config(user_id)
    if result.get("ok"):
        db.set_user_state(user_id, "config_delivered")
        realtime.publish("config_delivered", {"user_id": user_id,
                                             "config_id": result["config"]["id"]})
    return result


def welcome_text() -> str:
    """Intro text is editable by admins; never hardcoded in a handler."""
    from . import settings

    return settings.welcome_text()

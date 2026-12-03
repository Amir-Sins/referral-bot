"""Secure real-time bridge between the Telegram bot and the web app.

The transport is a shared, append-only ``events`` table. It works both when
bot and web app run in one process (local SQLite) and when they run on two
hosts (shared PostgreSQL). SSE streams new rows to the browser; the bot polls
for events written by the web process. Every SSE connection uses a short-lived
HMAC-signed token (see ``app/security.py``) and replay-protected nonces.
"""
from __future__ import annotations

import asyncio
import json
import logging

from . import database as db

logger = logging.getLogger(__name__)


def publish(event_type: str, payload: dict | None = None, source: str = "bot") -> int:
    """Publish an event to the shared bus (called by both bot and web app)."""
    try:
        return db.publish_event(event_type, payload, source)
    except Exception as exc:  # never break a Telegram handler for telemetry
        logger.warning("Could not publish event %s: %s", event_type, exc)
        return 0


async def stream(token_user_id: int, last_id: int = 0, poll: float = 1.0):
    """Async SSE generator: yields ``event:`` frames for new rows.

    ``token_user_id`` is only used to bind the stream to an authenticated user;
    events themselves are public within the app (no private payloads are sent).
    """
    cursor = max(0, int(last_id))
    # Skip older events on first connect so a reconnect never floods the client.
    latest = db.fetch_events(limit=1)
    if latest and cursor == 0:
        cursor = latest[0]["id"]
    while True:
        try:
            rows = db.fetch_events(since_id=cursor, limit=50)
        except Exception as exc:  # pragma: no cover - transient DB error
            logger.debug("SSE poll failed: %s", exc)
            rows = []
        for row in rows:
            cursor = row["id"]
            yield {
                "id": row["id"],
                "event": row["event_type"],
                "data": json.dumps({
                    "id": row["id"],
                    "type": row["event_type"],
                    "source": row["source"],
                    "payload": json.loads(row["payload"] or "{}"),
                    "created_at": row["created_at"],
                }, separators=(",", ":")),
            }
        await asyncio.sleep(poll)


async def process_web_events(application=None) -> int:
    """Deliver side effects of web-originated events inside the bot process."""
    processed = 0
    for event in db.fetch_unprocessed_events("web", limit=50):
        kind = event["event_type"]
        try:
            payload = json.loads(event["payload"] or "{}")
        except (TypeError, ValueError):
            payload = {}
        # The web app already sends its own Telegram notifications; the bot
        # only needs to keep local state consistent here.
        if kind == "membership_verified":
            logger.info("Web verified membership for user %s", payload.get("user_id"))
        elif kind == "referral_confirmed":
            logger.info("Web confirmed referral %s", payload.get("referred_id"))
        elif kind == "config_claimed":
            logger.info("Web issued config to user %s", payload.get("user_id"))
        elif kind == "telegram_update" and application is not None:
            # Secure webhook delivery: the web process validated the secret
            # token, the bot process feeds the update into its Application.
            from telegram import Update

            update = Update.de_json(payload.get("update"), application.bot)
            if update is not None:
                await application.process_update(update)
        db.mark_event_processed(event["id"])
        processed += 1
    return processed


RETRY_TEXT = {
    "welcome": "🎉 خوش آمدید!",
    "added_notice": "ربات با موفقیت اضافه شد",
    "admin_notice": "ربات با موفقیت ادمین شد",
}


async def process_retries(application=None) -> int:
    """Deliver queued Telegram sends with exponential backoff, max 6 tries."""
    if application is None:
        return 0
    done = 0
    for job in db.fetch_due_retries():
        try:
            payload = json.loads(job["payload"] or "{}")
        except (TypeError, ValueError):
            payload = {}
        try:
            await application.bot.send_message(
                chat_id=payload["chat_id"],
                text=RETRY_TEXT.get(job["job_type"], "ربات"),
            )
            db.finish_retry(job["id"])
        except Exception as exc:  # 429 / flood / blocked -> bounded retry
            db.finish_retry(job["id"], error=str(exc))
        done += 1
    return done


async def event_poller(interval: float = 2.0, application=None) -> None:
    """Background task started by the bot to consume web-side events."""
    while True:
        try:
            await process_web_events(application)
            await process_retries(application)
        except Exception as exc:  # pragma: no cover - keep the loop alive
            logger.debug("Event poller error: %s", exc)
        await asyncio.sleep(interval)

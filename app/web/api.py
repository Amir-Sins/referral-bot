"""JSON API: user dashboard, invite links, leaderboard and admin panel."""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .. import config
from .. import database as db
from .. import membership as mm
from .. import realtime
from .. import security
from .. import services
from .. import settings
from ..utils import make_ref_code
from . import auth
from . import ratelimit

router = APIRouter(prefix="/api", tags=["api"])

HEX = re.compile(r"^#[0-9a-fA-F]{3,8}$")


# ------------------------------------------------------------------ identity

def resolve_identity(request: Request) -> Optional[dict]:
    """Authenticate with Telegram's signed initData only."""
    init_data = request.headers.get("x-telegram-init-data") or ""
    if not init_data:
        header = request.headers.get("authorization", "")
        if header.lower().startswith("tma "):
            init_data = header[4:].strip()
    if not init_data:
        return None
    verified = auth.verify_init_data(init_data)
    if not verified or not verified.get("user"):
        return None
    return {"user_id": None, "telegram": verified["user"], "auth_date": verified["auth_date"]}


def require_identity(request: Request) -> dict:
    identity = resolve_identity(request)
    if not identity:
        raise HTTPException(status_code=401, detail="برای ورود، اپ را از داخل تلگرام باز کنید.")
    return identity


def require_admin(identity: dict = Depends(require_identity)) -> dict:
    telegram = identity.get("telegram") or {}
    user_id = identity.get("user_id") or telegram.get("id")
    if identity.get("role") == "admin":
        return identity
    if user_id is not None and config.is_admin(int(user_id)):
        return identity
    raise HTTPException(status_code=403, detail="دسترسی فقط برای مدیران.")


def current_user_row(identity: dict) -> dict:
    """Load the user, creating it for Mini App visitors without /start."""
    tg = identity.get("telegram") or {}
    user_id = identity.get("user_id") or tg.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="شناسه کاربر پیدا نشد.")
    row = db.get_user(int(user_id))
    if row is None:
        db.create_user(
            int(user_id),
            tg.get("username"),
            tg.get("first_name") or "کاربر",
            make_ref_code(),
        )
        with db.get_conn() as conn:
            conn.execute(
                "UPDATE users SET source = 'web' WHERE user_id = ?", (int(user_id),)
            )
        row = db.get_user(int(user_id))
    elif tg:
        db.touch_user(int(user_id), tg.get("username"), tg.get("first_name"))
    return row


def require_verified(identity: dict) -> dict:
    """Web rewards follow the same gate as the bot (shared database)."""
    user = current_user_row(identity)
    if not _is_admin(identity, user["user_id"]) and not db.is_verified(user["user_id"]):
        raise HTTPException(
            status_code=403,
            detail="ابتدا در تمام چنلها عضو شوید و دکمهٔ تایید عضویت را بزنید.",
        )
    return user


def _is_admin(identity: dict, user_id: int) -> bool:
    return identity.get("role") == "admin" or config.is_admin(user_id)


def _public_name(username: Optional[str], first_name: Optional[str], user_id: int) -> str:
    return first_name or username or f"کاربر {user_id}"


def _leaderboard(limit: int, me_id: int):
    rows = db.get_top(limit)
    result = []
    for index, row in enumerate(rows, start=1):
        result.append(
            {
                "rank": index,
                "name": _public_name(row["username"], row["first_name"], row["user_id"]),
                "username": row["username"],
                "count": row["cnt"],
                "is_me": row["user_id"] == me_id,
            }
        )
    return result


# ------------------------------------------------------------------- payloads

def me_payload(identity: dict) -> dict:
    user = current_user_row(identity)
    stats = db.get_stats(user["user_id"])
    reward = db.reward_state(user["user_id"])
    threshold = settings.reward_threshold()
    bot_username = settings.bot_username()
    total_users = db.overview()["total_users"] if _is_admin(identity, user["user_id"]) else None
    return {
        "profile": {
            "user_id": user["user_id"],
            "username": user["username"],
            "first_name": user["first_name"] or "کاربر",
            "ref_code": user["ref_code"],
            "created_at": user["created_at"],
        },
        "invite_link": settings.ref_link(user["ref_code"]),
        "bot_username": bot_username,
        "channel": {
            "id": settings.channel_id(),
            "link": settings.invite_link(),
        },
        "stats": {
            "confirmed": stats["confirmed"],
            "pending": stats["pending"],
            "rank": stats["rank"],
            "total_users": total_users,
        },
        "reward": {
            "threshold": threshold,
            "progress": min(stats["confirmed"], threshold),
            "remaining": max(0, threshold - stats["confirmed"]),
            "balance": reward["balance"],
            "cost": reward["cost"],
            "can_claim": reward["can_claim"],
            "reason": reward["reason"],
            "configs": len(reward["configs"]),
            "stock": reward["stock"],
        },
        "is_admin": _is_admin(identity, user["user_id"]),
        "verified": _is_admin(identity, user["user_id"]) or db.is_verified(user["user_id"]),
        "channels": settings.channels(),
        "leaderboard_preview": _leaderboard(3, user["user_id"]),
        "recent": db.list_referrals(user["user_id"], limit=4),
        "webapp_ready": config.WEBAPP_URL.startswith("https://"),
    }


# ---------------------------------------------------------------------- auth

def _webhook_secret() -> str:
    raw = os.getenv("WEBHOOK_SECRET", "").strip()
    if raw:
        return raw
    return hmac.new(
        b"webhook-secret-salt", config.BOT_TOKEN.encode(), hashlib.sha256
    ).hexdigest()


@router.post("/telegram/webhook/{secret}")
async def telegram_webhook(secret: str, request: Request):
    """Secure webhook: verified secret token, then relayed to the bot bus."""
    expected = _webhook_secret()
    header_secret = request.headers.get("x-telegram-bot-api-secret-token", "")
    if not hmac.compare_digest(secret, expected):
        raise HTTPException(status_code=401, detail="Webhook secret نامعتبر است.")
    if header_secret and not hmac.compare_digest(header_secret, expected):
        raise HTTPException(status_code=401, detail="Secret token هدر نامعتبر است.")
    ratelimit.guard("webhook", "global", 600, 60, "ورودی وب\u200cهوک زیادی دریافت شد.")
    body = await request.body()
    try:
        data = json.loads(body)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="بدنهٔ درخواست JSON معتبر نیست.")
    if not isinstance(data, dict) or "update_id" not in data:
        raise HTTPException(status_code=400, detail="ساختار آپدیت تلگرام نامعتبر است.")
    if not db.claim_update(int(data["update_id"])):
        return {"ok": True, "duplicate": True}  # idempotent webhook replay
    realtime.publish("telegram_update", {"update": data}, source="web")
    return {"ok": True}


class EventIn(BaseModel):
    event_type: str = Field(..., min_length=3, max_length=60,
                            pattern=r"^[a-z_]+$")
    payload: dict = Field(default_factory=dict)
    source: str = Field(default="bot", pattern="^(bot|web)$")


@router.post("/internal/events")
async def internal_events(request: Request):
    """HMAC-signed, replay-protected channel used by the bot process."""
    body = await request.body()
    if not security.verify_signature(
        request.method, request.url.path, body,
        request.headers.get("x-signature", ""),
    ):
        raise HTTPException(status_code=401, detail="امضای درخواست نامعتبر است.")
    try:
        data = EventIn(**json.loads(body))
    except Exception:
        raise HTTPException(status_code=400, detail="دادهٔ رویداد نامعتبر است.")
    event_id = realtime.publish(data.event_type, data.payload, source=data.source)
    return {"ok": True, "event_id": event_id}


@router.get("/health")
def health():
    return {"status": "ok", "bot": bool(config.BOT_TOKEN)}


@router.get("/session")
def session_state(request: Request):
    return {"authenticated": bool(resolve_identity(request))}


@router.get("/me")
def me(request: Request, identity: dict = Depends(require_identity)):
    payload = me_payload(identity)
    # A Mini App opened with ?code=... carries an invite just like /start does.
    code = request.query_params.get("code", "").strip()
    if code and not payload["verified"]:
        candidate = db.get_user_by_ref_code(code)
        user_id = payload["profile"]["user_id"]
        if candidate and candidate["user_id"] != user_id:
            db.set_pending_referrer(user_id, candidate["user_id"])
    return payload


# ------------------------------------------------------------- membership gate

@router.get("/realtime/token")
def realtime_token(request: Request, identity: dict = Depends(require_identity)):
    """Short-lived, HMAC-signed, one-time token for the SSE stream."""
    user = current_user_row(identity)
    ratelimit.guard(
        "sse-token", str(user["user_id"]), 30, 3600,
        "تعداد درخواستهای زیادی برای ارتباط آنی فرستادید.",
    )
    return {"token": security.mint_token(user["user_id"]), "expires_in": security.TOKEN_TTL}


@router.get("/events")
async def events(request: Request, token: str = Query(default="", max_length=2048)):
    """Server-Sent Events: every state change appears here in real time."""
    auth = request.headers.get("authorization", "")
    raw = token or (auth[7:].strip() if auth.lower().startswith("bearer ") else "")
    claims = security.verify_token(raw)
    if not claims:
        raise HTTPException(status_code=401, detail="توکن ارتباط آنی نامعتبر یا منقضی است.")
    last_id = request.headers.get("last-event-id", "") or request.query_params.get("since", "0")
    try:
        cursor = max(0, int(last_id))
    except (TypeError, ValueError):
        cursor = 0

    async def frames():
        yield ": connected\n\n"
        async for event in realtime.stream(claims["uid"], cursor):
            yield (
                f"id: {event['id']}\nevent: {event['event']}\ndata: {event['data']}\n\n"
            )

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/membership")
async def membership_state(identity: dict = Depends(require_identity)):
    """Same validation as the bot, so the Mini App never grants early access."""
    user = current_user_row(identity)
    joined, details = await mm.check_with_http(user_id=user["user_id"])
    admin = _is_admin(identity, user["user_id"])
    return {
        "verified": admin or db.is_verified(user["user_id"]),
        "all_joined": admin or joined,
        "channels": details,
    }


@router.post("/membership/confirm")
async def membership_confirm(request: Request, identity: dict = Depends(require_identity)):
    """Verify all channels and register the referral on first confirmation."""
    user = current_user_row(identity)
    ratelimit.guard(
        "membership", str(user["user_id"]), 20, 3600,
        "تایید عضویت زیادی فرستادید؛ کمی بعد دوباره تلاش کنید.",
    )
    joined, details = await mm.check_with_http(user_id=user["user_id"])
    if not joined:
        return {"ok": False, "verified": False, "channels": details}

    idempotency_key = request.headers.get("idempotency-key", "")[:200] or None
    result = services.confirm_membership(
        user["user_id"],
        [(item["chat_id"], item["joined"]) for item in details],
        idempotency_key=idempotency_key,
    )
    realtime.publish(
        "membership_verified", {"user_id": user["user_id"]}, source="web"
    )
    if result.get("referrer"):
        await mm.notify_referrer(result["referrer"]["user_id"], result.get("referred_name", ""))
    return {"ok": True, "verified": True, "channels": details}


# -------------------------------------------------------------------- user

@router.get("/referrals")
def referrals(
    status: Optional[str] = Query(default=None, pattern="^(pending|confirmed)$"),
    limit: int = Query(default=50, ge=1, le=200),
    identity: dict = Depends(require_identity),
):
    user = current_user_row(identity)
    items = db.list_referrals(user["user_id"], status=status, limit=limit)
    counts = db.get_stats(user["user_id"])
    return {
        "items": [
            {
                "referred_id": item["referred_id"],
                "name": _public_name(item["username"], item["first_name"], item["referred_id"]),
                "username": item["username"],
                "status": item["status"],
                "created_at": item["created_at"],
                "confirmed_at": item["confirmed_at"],
            }
            for item in items
        ],
        "stats": counts,
    }


@router.get("/leaderboard")
def leaderboard(
    limit: int = Query(default=20, ge=3, le=100),
    identity: dict = Depends(require_identity),
):
    user = current_user_row(identity)
    return {"items": _leaderboard(limit, user["user_id"]), "me": user["user_id"]}


@router.get("/qr.svg")
def qr_svg(
    code: str = Query(min_length=3, max_length=64),
    color: str = Query(default="#111827"),
    identity: dict = Depends(require_identity),
):
    link = settings.ref_link(code)
    if not link:
        raise HTTPException(status_code=404, detail="نام کاربری ربات هنوز مشخص نیست.")
    try:
        import qrcode
        import qrcode.image.svg
    except ImportError:  # pragma: no cover
        raise HTTPException(status_code=501, detail="کتابخانه qrcode نصب نیست.")
    fill = color if HEX.match(color) else "#111827"
    qr = qrcode.QRCode(box_size=10, border=2, image_factory=qrcode.image.svg.SvgPathImage)
    qr.add_data(link)
    qr.make(fit=True)
    image = qr.make_image(fill_color=fill, back_color="transparent")
    buffer = io.BytesIO()
    image.save(buffer)
    return Response(
        content=buffer.getvalue(),
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=3600"},
    )


# ------------------------------------------------------------------- rewards

@router.get("/reward")
def reward_state(identity: dict = Depends(require_identity)):
    user = current_user_row(identity)
    return db.reward_state(user["user_id"])


@router.post("/reward/claim")
def reward_claim(request: Request, identity: dict = Depends(require_identity)):
    user = require_verified(identity)
    ratelimit.guard(
        "claim", str(user["user_id"]), 20, 3600,
        "درخواست‌های زیادی برای دریافت کانفیگ فرستادید؛ کمی بعد دوباره تلاش کنید.",
    )
    key = request.headers.get("idempotency-key", "")[:200] or None
    result = services.claim_config(user["user_id"], idempotency_key=key)
    if not result.get("ok"):
        result["state"] = db.reward_state(user["user_id"])
    return result


@router.post("/reward/request")
def reward_request(identity: dict = Depends(require_identity)):
    user = require_verified(identity)
    ratelimit.guard(
        "restock", str(user["user_id"]), 10, 3600,
        "درخواست‌های زیادی ثبت شد؛ بعداً دوباره تلاش کنید.",
    )
    created = db.queue_request(user["user_id"])
    return {"ok": True, "created": created, "state": db.reward_state(user["user_id"])}


# -------------------------------------------------------------------- admin

class SettingsIn(BaseModel):
    channel_id: Optional[str] = Field(default=None, max_length=120)
    channel_invite_link: Optional[str] = Field(default=None, max_length=300)
    reward_threshold: Optional[int] = Field(default=None, ge=1, le=1000)
    config_cost: Optional[int] = Field(default=None, ge=1, le=1000)
    configs_per_day: Optional[int] = Field(default=None, ge=1, le=50)
    config_trial: Optional[bool] = None
    group_welcome_text: Optional[str] = Field(default=None, max_length=2000)


@router.get("/admin/overview")
def admin_overview(identity: dict = Depends(require_admin)):
    data = db.overview()
    data["channel"] = {"id": settings.channel_id(), "link": settings.invite_link()}
    data["reward_threshold"] = settings.reward_threshold()
    data["configs"] = db.config_stats()
    data["pending"] = db.list_pending(8)
    data["recent_users"] = db.list_users(page=1, page_size=6)["items"]
    return data


@router.get("/admin/users")
def admin_users(
    q: str = Query(default="", max_length=80),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=5, le=100),
    identity: dict = Depends(require_admin),
):
    return db.list_users(query=q, page=page, page_size=page_size)


@router.get("/admin/settings")
def admin_settings(identity: dict = Depends(require_admin)):
    return {
        "channel_id": settings.channel_id(),
        "channel_invite_link": settings.invite_link(),
        "reward_threshold": settings.reward_threshold(),
        "config_cost": settings.config_cost(),
        "configs_per_day": settings.configs_per_day(),
        "config_trial": settings.trial_enabled(),
        "bot_username": settings.bot_username(),
        "webapp_url": config.WEBAPP_URL,
        "group_welcome_text": settings.welcome_text(),
    }


@router.put("/admin/settings")
def admin_settings_update(body: SettingsIn, identity: dict = Depends(require_admin)):
    settings.update(
        body.channel_id, body.channel_invite_link, body.reward_threshold,
        cost=body.config_cost, per_day=body.configs_per_day, trial=body.config_trial,
    )
    if body.group_welcome_text is not None:
        settings.update_welcome_text(body.group_welcome_text)
    realtime.publish("settings_updated", {"by": identity.get("user_id")}, source="web")
    return admin_settings(identity)


class ChannelIn(BaseModel):
    chat_id: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=120)
    invite_link: str = Field(default="", max_length=300)
    position: int = Field(default=0, ge=0, le=1000)


class ChannelsIn(BaseModel):
    channels: list[ChannelIn] = Field(default_factory=list, max_length=20)


@router.get("/admin/channels")
def admin_channels(identity: dict = Depends(require_admin)):
    return {"items": settings.channels()}


@router.put("/admin/channels")
def admin_channels_update(body: ChannelsIn, identity: dict = Depends(require_admin)):
    """Replace the channel list shown as glass buttons in the bot."""
    items = [item.model_dump() for item in body.channels]
    realtime.publish("channels_updated", {"count": len(items)}, source="web")
    return {"items": db.replace_channels(items)}


@router.post("/admin/pending/{referred_id}/confirm")
def admin_confirm(referred_id: int, identity: dict = Depends(require_admin)):
    referrer = db.admin_confirm(referred_id)
    if referrer is None:
        raise HTTPException(status_code=404, detail="دعوت در حال انتظاری با این شناسه نیست.")
    return {"ok": True, "referrer_id": referrer}


@router.get("/admin/pending")
def admin_pending(
    limit: int = Query(default=50, ge=1, le=200),
    identity: dict = Depends(require_admin),
):
    return {"items": db.list_pending(limit)}


@router.get("/config")
def client_config(request: Request):
    return {
        "webapp_url": config.WEBAPP_URL,
        "bot_username": settings.bot_username(),
        "channel_link": settings.invite_link(),
        "channels": settings.channels(),
    }


# ------------------------------------------------------- admin: config stock

class ConfigImportIn(BaseModel):
    uris: str = Field(..., min_length=1, max_length=20000)
    label: Optional[str] = Field(default=None, max_length=60)
    points_cost: Optional[int] = Field(default=None, ge=0, le=1000)


class BlockIn(BaseModel):
    blocked: bool = True


@router.get("/admin/configs")
def admin_configs(
    status: Optional[str] = Query(default=None, pattern="^(available|assigned|disabled)$"),
    q: str = Query(default="", max_length=80),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=5, le=100),
    identity: dict = Depends(require_admin),
):
    data = db.list_configs(status=status, query=q, page=page, page_size=page_size)
    data["stats"] = db.config_stats()
    return data


@router.post("/admin/configs")
def admin_configs_import(body: ConfigImportIn, identity: dict = Depends(require_admin)):
    ratelimit.guard("import", str((identity.get("telegram") or {}).get("id") or "admin"),
                    60, 3600, "ورود انبوه بیش از حد؛ کمی بعد دوباره تلاش کنید.")
    lines = [line for line in body.uris.replace(",", "\n").splitlines() if line.strip()]
    cost = body.points_cost if body.points_cost is not None else settings.config_cost()
    result = db.add_configs(lines, points_cost=cost, label=body.label)
    result["stats"] = db.config_stats()
    return result


@router.post("/admin/configs/{config_id}/{action}")
def admin_config_action(
    config_id: int,
    action: str,
    identity: dict = Depends(require_admin),
):
    if action not in {"disable", "restore"}:
        raise HTTPException(status_code=400, detail="عملیات نامعتبر است.")
    if not db.set_config_status(config_id, action):
        raise HTTPException(status_code=409, detail="این کانفیگ قابل تغییر نیست.")
    return {"ok": True, "stats": db.config_stats()}


@router.delete("/admin/configs/{config_id}")
def admin_config_delete(config_id: int, identity: dict = Depends(require_admin)):
    if not db.delete_config(config_id):
        raise HTTPException(status_code=409, detail="فقط کانفیگ واگذارنشده حذف می‌شود.")
    return {"ok": True, "stats": db.config_stats()}


@router.get("/admin/reward/requests")
def admin_reward_requests(
    limit: int = Query(default=50, ge=1, le=200),
    identity: dict = Depends(require_admin),
):
    return {"items": db.waiting_requests(limit)}


@router.post("/admin/reward/requests/{request_id}/fulfill")
def admin_reward_fulfill(request_id: int, identity: dict = Depends(require_admin)):
    result = db.fulfill_request(request_id)
    if result.get("reason") == "missing":
        raise HTTPException(status_code=404, detail="درخواست در انتظاری با این شناسه نیست.")
    return result


@router.post("/admin/reward/requests/{request_id}/cancel")
def admin_reward_cancel(request_id: int, identity: dict = Depends(require_admin)):
    if not db.cancel_request(request_id):
        raise HTTPException(status_code=404, detail="درخواست در انتظاری با این شناسه نیست.")
    return {"ok": True}


@router.post("/admin/users/{user_id}/block")
def admin_block_user(user_id: int, body: BlockIn, identity: dict = Depends(require_admin)):
    if not db.set_blocked(user_id, body.blocked):
        raise HTTPException(status_code=404, detail="کاربر پیدا نشد.")
    return {"ok": True, "blocked": body.blocked}

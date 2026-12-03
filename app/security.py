"""Security primitives for the bot <-> web-app communication layer.

All tokens are HS256-style compact tokens: ``base64url(header).base64url(payload).sig``.
Every signed request carries ``X-Signature: v1=<ts>.<nonce>.<hex>`` over a
canonical string, and nonces are stored in the database so replayed requests
are rejected even across bot/web processes.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from typing import Optional

from . import config
from . import database as db

logger = logging.getLogger(__name__)

TOKEN_TTL = 60          # realtime SSE token lifetime (seconds)
REQUEST_TTL = 300       # signed internal request lifetime (seconds)
NONCE_TTL = 600


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def internal_secret() -> bytes:
    """A dedicated secret derived from BOT_TOKEN unless explicitly configured."""
    raw = os.getenv("INTERNAL_API_SECRET", "").strip()
    if raw:
        return raw.encode()
    if not config.BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN or INTERNAL_API_SECRET is required")
    return hmac.new(b"internal-api-salt", config.BOT_TOKEN.encode(), hashlib.sha256).digest()


def mint_token(user_id: int, ttl: int = TOKEN_TTL, purpose: str = "sse") -> str:
    header = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64(json.dumps(
        {"uid": int(user_id), "purpose": purpose, "iat": int(time.time()),
         "exp": int(time.time()) + ttl, "nonce": secrets.token_urlsafe(12)},
        separators=(",", ":"),
    ).encode())
    signing = f"{header}.{payload}".encode()
    signature = _b64(hmac.new(internal_secret(), signing, hashlib.sha256).digest())
    return f"{header}.{payload}.{signature}"


def verify_token(token: str, purpose: str = "sse") -> Optional[dict]:
    if not token or len(token) > 2048:
        return None
    parts = token.split(".")
    if len(parts) != 3:
        return None
    header, payload, signature = parts
    try:
        expected = _b64(hmac.new(internal_secret(), f"{header}.{payload}".encode(),
                                 hashlib.sha256).digest())
        if not hmac.compare_digest(expected, signature):
            return None
        body = json.loads(_unb64(payload))
    except Exception:
        return None
    now = int(time.time())
    if body.get("purpose") != purpose or body.get("exp", 0) <= now or body.get("iat", 0) > now + 60:
        return None
    nonce = str(body.get("nonce") or "")
    if not nonce or not db.remember_nonce(f"token:{nonce}", NONCE_TTL):
        return None  # replay or already used
    return body


def canonical_string(method: str, path: str, body: bytes, ts: str, nonce: str) -> str:
    digest = hashlib.sha256(body or b"").hexdigest()
    return f"{method.upper()}\n{path}\n{digest}\n{ts}\n{nonce}"


def sign_request(method: str, path: str, body: bytes = b"") -> dict:
    ts, nonce = str(int(time.time())), secrets.token_urlsafe(16)
    signature = _b64(hmac.new(
        internal_secret(), canonical_string(method, path, body, ts, nonce).encode(),
        hashlib.sha256,
    ).digest())
    return {"X-Signature": f"v1={ts}.{nonce}.{signature}"}


def verify_signature(method: str, path: str, body: bytes, header: str) -> bool:
    """Verify HMAC signature and reject replays (timestamp + one-time nonce)."""
    if not header or not header.startswith("v1="):
        return False
    try:
        ts, nonce, signature = header[3:].split(".", 2)
        if abs(int(time.time()) - int(ts)) > REQUEST_TTL:
            return False
        expected = _b64(hmac.new(
            internal_secret(), canonical_string(method, path, body, ts, nonce).encode(),
            hashlib.sha256,
        ).digest())
        if not hmac.compare_digest(expected, signature):
            return False
    except (ValueError, TypeError):
        return False
    return db.remember_nonce(f"request:{nonce}", NONCE_TTL)

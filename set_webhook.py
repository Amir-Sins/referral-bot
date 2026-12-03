"""Configure Telegram webhook with secret token (secure production mode).

Usage:
    python set_webhook.py https://your-domain.example

WEBHOOK_SECRET is read from .env; /api/telegram/webhook/<secret> must be
reachable over HTTPS. Telegram's secret token is sent in the header
X-Telegram-Bot-Api-Secret-Token and verified by the FastAPI app.
"""
from __future__ import annotations

import os
import sys

import httpx
from dotenv import load_dotenv

from app.web.api import _webhook_secret

load_dotenv()

if len(sys.argv) != 2:
    raise SystemExit("Usage: python set_webhook.py https://your-domain.example")

base = sys.argv[1].strip().rstrip("/")
token = os.getenv("BOT_TOKEN", "").strip()
if not token:
    raise SystemExit("BOT_TOKEN تنظیم نشده است.")

secret = _webhook_secret()
url = f"{base}/api/telegram/webhook/{secret}"
response = httpx.post(
    f"https://api.telegram.org/bot{token}/setWebhook",
    json={
        "url": url,
        "secret_token": secret,
        "allowed_updates": [
            "message", "callback_query", "chat_join_request",
            "my_chat_member", "chat_member",
        ],
        "drop_pending_updates": True,
    },
    timeout=20,
)
print(response.status_code, response.text)

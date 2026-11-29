"""FastAPI application: JSON API plus the single-page dashboard."""
from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .. import config
from .. import database as db
from . import api, ratelimit

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
INDEX_FILE = os.path.join(STATIC_DIR, "index.html")

# Telegram opens the Mini App in an iframe; only its own hosts may embed us.
FRAME_ANCESTORS = "frame-ancestors https://web.telegram.org https://*.telegram.org https://*.t.me"

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-DNS-Prefetch-Control": "off",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=(), payment=()",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self' https://telegram.org; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self'; "
        "form-action 'self'; "
        "base-uri 'none'; "
        "object-src 'none'; "
        f"{FRAME_ANCESTORS}"
    ),
}


@asynccontextmanager
async def lifespan(_: FastAPI):
    ratelimit.start_cleanup()
    for problem in config.deployment_problems():
        logging.getLogger(__name__).warning("⚠️  %s", problem)
    yield


def create_app() -> FastAPI:
    db.init_db()

    docs_enabled = config.API_DOCS
    app = FastAPI(
        title="Referral Bot WebApp",
        description="داشبورد ربات دعوت تلگرام",
        docs_url="/api/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )
    app.include_router(api.router)

    if config.TRUSTED_HOSTS:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=config.TRUSTED_HOSTS)
    app.add_middleware(GZipMiddleware, minimum_size=800)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)

        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)

        forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
        is_https = request.url.scheme == "https" or forwarded == "https"
        if is_https:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )

        path = request.url.path
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        elif path == "/" or path.endswith(".html"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.middleware("http")
    async def spa_fallback(request: Request, call_next):
        response = await call_next(request)
        if (
            response.status_code == 404
            and not request.url.path.startswith("/api")
            and "." not in request.url.path.rsplit("/", 1)[-1]
        ):
            return FileResponse(INDEX_FILE, headers={"Cache-Control": "no-cache"})
        return response

    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

    return app


app = create_app()

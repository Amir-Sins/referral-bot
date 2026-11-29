#!/usr/bin/env python3
"""Run the web dashboard and (optionally) the Telegram bot in one process."""
from __future__ import annotations

import logging
import threading

import uvicorn

from app import config
from app.web.server import create_app


def start_web(server_app) -> None:
    uvicorn.run(
        server_app,
        host=config.WEB_HOST,
        port=config.WEB_PORT,
        log_level="info",
        access_log=False,
    )


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        level=logging.INFO,
    )
    for problem in config.deployment_problems():
        logging.warning("⚠️  %s", problem)

    server_app = create_app()

    if not config.RUN_BOT:
        logging.info(
            "🌐 وب‌اپ روی http://%s:%s اجرا شد (ربات غیرفعال)", config.WEB_HOST, config.WEB_PORT
        )
        uvicorn.run(
            server_app,
            host=config.WEB_HOST,
            port=config.WEB_PORT,
            log_level="info",
        )
        return

    web_thread = threading.Thread(target=start_web, args=(server_app,), daemon=True)
    web_thread.start()
    logging.info("🌐 وب‌اپ روی http://%s:%s", config.WEB_HOST, config.WEB_PORT)

    from app.bot import run_bot

    try:
        run_bot()
    except KeyboardInterrupt:
        logging.info("خداحافظ 👋")


if __name__ == "__main__":
    main()

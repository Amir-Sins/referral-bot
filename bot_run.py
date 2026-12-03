"""Entrypoint for hosting only the Telegram bot (e.g. on pella.app).

The web dashboard runs separately on Vercel; both processes share the same
PostgreSQL database (DATABASE_URL), so no local SQLite file is needed.
"""
from app.bot import run_bot

if __name__ == "__main__":
    run_bot()

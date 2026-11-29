"""Entrypoint for hosting only the Telegram bot (e.g. on pella.app).

The web dashboard runs separately on Vercel; both processes share the same
Turso database, so no local SQLite file is needed on either host.
"""
from app.bot import run_bot

if __name__ == "__main__":
    run_bot()

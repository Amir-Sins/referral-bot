"""One-time copy of the local SQLite database into a remote Turso database.

Run locally (not on Vercel):
    pip install libsql python-dotenv
    TURSO_DATABASE_URL=libsql://... TURSO_AUTH_TOKEN=... python migrate_to_turso.py
"""
from __future__ import annotations

import os
import sqlite3

from dotenv import load_dotenv

load_dotenv()

URL = os.getenv("TURSO_DATABASE_URL", "").strip()
TOKEN = os.getenv("TURSO_AUTH_TOKEN", "").strip()
LOCAL = os.getenv("DB_PATH", "data/bot.db")

if not URL or not TOKEN:
    raise SystemExit("TURSO_DATABASE_URL و TURSO_AUTH_TOKEN را تنظیم کنید.")

import libsql  # noqa: E402
from app import database as db  # noqa: E402

TABLES = ("users", "referrals", "settings", "vpn_configs", "config_requests")

# Create the schema remotely using the same code the app uses.
db.init_db()

src = sqlite3.connect(LOCAL)
src.row_factory = sqlite3.Row
dst = libsql.connect(database=URL, auth_token=TOKEN)

try:
    for table in TABLES:
        rows = src.execute(f"SELECT * FROM {table}").fetchall()
        if not rows:
            print(f"{table}: 0 rows")
            continue
        columns = list(rows[0].keys())
        placeholders = ", ".join("?" for _ in columns)
        sql = f"INSERT OR REPLACE INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
        for row in rows:
            dst.execute(sql, [row[column] for column in columns])
        dst.commit()
        print(f"{table}: {len(rows)} rows")
finally:
    src.close()
    dst.close()

print("✅ انتقال تمام شد. حالا می‌توانید وباپ را روی Vercel و ربات را روی pella اجرا کنید.")

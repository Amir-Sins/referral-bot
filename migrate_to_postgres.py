"""Copy an existing SQLite database into PostgreSQL.

Run locally (not on Vercel):

    pip install "psycopg[binary]" python-dotenv
    DATABASE_URL="postgresql://..." python migrate_to_postgres.py

By default the source is the local ``DB_PATH`` SQLite file. For a one-time
import of an old Turso database, install ``libsql`` temporarily and set
``SOURCE_TURSO_DATABASE_URL`` / ``SOURCE_TURSO_AUTH_TOKEN``. Turso is no
longer used at runtime; this path only preserves existing data.
"""
from __future__ import annotations

import os
import sqlite3

from dotenv import load_dotenv

load_dotenv()

TARGET = os.getenv("DATABASE_URL", "").strip()
LOCAL = os.getenv("SOURCE_DB_PATH", os.getenv("DB_PATH", "data/bot.db"))
TURSO_URL = os.getenv("SOURCE_TURSO_DATABASE_URL", "").strip()
TURSO_TOKEN = os.getenv("SOURCE_TURSO_AUTH_TOKEN", "").strip()

if not TARGET:
    raise SystemExit("DATABASE_URL (PostgreSQL) را تنظیم کنید.")

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

# Create the schema on the target using the application's own DDL.
os.environ["DATABASE_URL"] = TARGET
from app import database as db  # noqa: E402

db.init_db()

TABLES = (
    "users", "referrals", "settings", "vpn_configs", "config_requests",
    "channels", "bot_messages", "chat_placements", "welcome_log", "events", "nonces",
    "membership_checks", "retry_queue", "processed_updates", "idempotency_keys", "audit_log",
)
SERIAL_TABLES = (
    "referrals", "vpn_configs", "config_requests", "channels", "bot_messages",
    "chat_placements", "welcome_log", "events", "membership_checks",
    "retry_queue", "audit_log",
)

if TURSO_URL and TURSO_TOKEN:
    try:
        import libsql  # noqa: E402
    except ImportError:
        raise SystemExit("برای خواندن دیتابیس Turso قدیمی موقتاً `pip install libsql` کنید.")
    src = libsql.connect(database=TURSO_URL, auth_token=TURSO_TOKEN)
else:
    src = sqlite3.connect(LOCAL)
    src.row_factory = sqlite3.Row

dst = psycopg.connect(TARGET, row_factory=dict_row)

try:
    for table in TABLES:
        try:
            cursor = src.execute(f"SELECT * FROM {table}")
            rows = cursor.fetchall()
        except Exception as exc:  # old databases have no channels/bot_messages
            print(f"{table}: skipped ({exc})")
            continue
        if not rows:
            print(f"{table}: 0 rows")
            continue
        columns = [description[0] for description in cursor.description]
        values = [tuple(row) for row in rows]
        placeholders = ", ".join(["%s"] * len(columns))
        sql = (
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders}) "
            "ON CONFLICT DO NOTHING"
        )
        with dst.cursor() as cur:
            cur.executemany(sql, values)
        dst.commit()
        print(f"{table}: {len(rows)} rows")

    for table in SERIAL_TABLES:
        with dst.cursor() as cur:
            cur.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                f"COALESCE((SELECT MAX(id) FROM {table}), 0) + 1, false)"
            )
        dst.commit()
finally:
    src.close()
    dst.close()

print("✅ انتقال به PostgreSQL تمام شد.")

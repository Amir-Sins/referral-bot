"""Database layer: PostgreSQL in production, SQLite for local dev and tests."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional

from . import config
from .config import DB_PATH

# Production uses one shared PostgreSQL server for both the bot and the web
# app. Local development / tests keep using SQLite without extra dependencies.
DATABASE_URL = config.DATABASE_URL
USE_POSTGRES = bool(DATABASE_URL)

try:  # psycopg3 is only needed when DATABASE_URL is configured
    import psycopg as _psycopg
    from psycopg import errors as _pg_errors

    _PG_ERROR = _pg_errors.UniqueViolation
except Exception:  # pragma: no cover - depends on optional dependency
    _psycopg = None
    _PG_ERROR = sqlite3.IntegrityError

_INTEGRITY_ERRORS = (sqlite3.IntegrityError, _PG_ERROR)


class _Row(dict):
    """Mapping-style row that also supports integer indexing."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


def _sql(sql: str) -> str:
    """Translate the SQLite ``?`` placeholders to psycopg's ``%s``."""
    return sql.replace("?", "%s") if USE_POSTGRES else sql


class _PGCursor:
    """Adapt a psycopg cursor to the mapping-style rows used everywhere else."""

    def __init__(self, cursor):
        self._cursor = cursor

    def execute(self, sql, params=()):
        self._cursor.execute(_sql(sql), tuple(params))
        return self

    def fetchone(self):
        row = self._cursor.fetchone()
        return _Row(dict(row)) if row is not None else None

    def fetchall(self):
        return [_Row(dict(row)) for row in self._cursor.fetchall()]

    @property
    def rowcount(self):
        return self._cursor.rowcount

    @property
    def lastrowid(self):
        return 0


class _PGConnection:
    """Minimal sqlite3-compatible facade over a psycopg3 connection."""

    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql, params=()):
        return _PGCursor(self._connection.execute(_sql(sql), tuple(params)))

    def cursor(self):
        return _PGCursor(self._connection.cursor())

    def commit(self):
        self._connection.commit()

    def rollback(self):
        self._connection.rollback()

    def close(self):
        self._connection.close()


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def get_conn():
    if USE_POSTGRES:
        if _psycopg is None:  # pragma: no cover - misconfigured deployment
            raise RuntimeError("psycopg[binary] is required when DATABASE_URL is set")
        from psycopg.rows import dict_row

        raw = _psycopg.connect(DATABASE_URL, row_factory=dict_row)
        conn = _PGConnection(raw)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return

    parent = os.path.dirname(DB_PATH)
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _ensure_column(conn, table: str, column: str, ddl: str) -> None:
    """Add a column to an older SQLite table without failing on a fresh one."""
    if USE_POSTGRES:
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {ddl}")
        except Exception:  # pragma: no cover - already present with another type
            pass
        return

    existing: set[str] = set()
    try:
        existing = {
            row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
    except Exception:  # pragma: no cover - driver without PRAGMA support
        pass
    if not existing:
        # Fallback for drivers without PRAGMA: a SELECT's cursor description
        # always lists the real columns of the table.
        try:
            cursor = conn.execute(f"SELECT * FROM {table} LIMIT 1")
            existing = {item[0] for item in (cursor.description or [])}
        except Exception:  # pragma: no cover - table genuinely missing
            return
    if existing and column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def _schema() -> tuple[str, ...]:
    """DDL shared by PostgreSQL and SQLite (with the tiny syntax differences)."""
    serial = "BIGSERIAL PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY AUTOINCREMENT"
    user_id = "BIGINT PRIMARY KEY" if USE_POSTGRES else "INTEGER PRIMARY KEY"
    return (
        f"""CREATE TABLE IF NOT EXISTS users (
            user_id             {user_id},
            username            TEXT,
            first_name          TEXT,
            ref_code            TEXT NOT NULL UNIQUE,
            referrer_id         BIGINT,
            referrer_username   TEXT,
            pending_referrer_id BIGINT,
            verified_at         TEXT,
            created_at          TEXT NOT NULL,
            last_seen_at        TEXT,
            source              TEXT DEFAULT 'bot',
            is_blocked          INTEGER DEFAULT 0
        )""",
        f"""CREATE TABLE IF NOT EXISTS referrals (
            id           {serial},
            referrer_id  BIGINT NOT NULL,
            referred_id  BIGINT NOT NULL UNIQUE,
            status       TEXT NOT NULL DEFAULT 'pending',
            created_at   TEXT NOT NULL,
            confirmed_at TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS settings (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )""",
        f"""CREATE TABLE IF NOT EXISTS vpn_configs (
            id           {serial},
            uri          TEXT NOT NULL UNIQUE,
            label        TEXT,
            kind         TEXT NOT NULL DEFAULT 'other',
            points_cost  INTEGER NOT NULL DEFAULT 0,
            spent_points INTEGER NOT NULL DEFAULT 0,
            status       TEXT NOT NULL DEFAULT 'available',
            assigned_to  BIGINT,
            assigned_at  TEXT,
            created_at   TEXT NOT NULL
        )""",
        f"""CREATE TABLE IF NOT EXISTS config_requests (
            id          {serial},
            user_id     BIGINT NOT NULL,
            status      TEXT NOT NULL DEFAULT 'waiting',
            created_at  TEXT NOT NULL,
            resolved_at TEXT
        )""",
        f"""CREATE TABLE IF NOT EXISTS channels (
            id          {serial},
            chat_id     TEXT NOT NULL UNIQUE,
            name        TEXT NOT NULL,
            invite_link TEXT,
            position    INTEGER NOT NULL DEFAULT 0,
            created_at  TEXT NOT NULL
        )""",
        f"""CREATE TABLE IF NOT EXISTS bot_messages (
            id         {serial},
            user_id    BIGINT NOT NULL,
            chat_id    BIGINT NOT NULL,
            message_id BIGINT NOT NULL,
            created_at TEXT NOT NULL
        )""",
        f"""CREATE TABLE IF NOT EXISTS chat_placements (
            id                  {serial},
            chat_id             BIGINT NOT NULL UNIQUE,
            chat_type           TEXT NOT NULL DEFAULT 'group',
            title               TEXT,
            chat_username       TEXT,
            added_by            BIGINT NOT NULL,
            adder_is_owner      INTEGER NOT NULL DEFAULT 0,
            owner_telegram_id   BIGINT,
            referral_code_owner TEXT,
            can_invite_users    INTEGER DEFAULT 0,
            can_send_messages   INTEGER DEFAULT 0,
            message_id          BIGINT,
            promoted            INTEGER NOT NULL DEFAULT 0,
            created_at          TEXT NOT NULL,
            added_at            TEXT,
            promoted_at         TEXT
        )""",
        f"""CREATE TABLE IF NOT EXISTS welcome_log (
            id         {serial},
            chat_id    BIGINT NOT NULL,
            user_id    BIGINT NOT NULL,
            message_id BIGINT,
            created_at TEXT NOT NULL,
            UNIQUE(chat_id, user_id)
        )""",
        f"""CREATE TABLE IF NOT EXISTS events (
            id           {serial},
            event_type   TEXT NOT NULL,
            source       TEXT NOT NULL DEFAULT 'bot',
            payload      TEXT NOT NULL DEFAULT '{{}}',
            created_at   TEXT NOT NULL,
            processed_at TEXT
        )""",
        """CREATE TABLE IF NOT EXISTS nonces (
            nonce      TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        )""",
        f"""CREATE TABLE IF NOT EXISTS membership_checks (
            id         {serial},
            user_id    BIGINT NOT NULL,
            chat_id    TEXT NOT NULL,
            status     TEXT NOT NULL,
            checked_at TEXT NOT NULL
        )""",
        f"""CREATE TABLE IF NOT EXISTS retry_queue (
            id          {serial},
            job_type    TEXT NOT NULL,
            payload     TEXT NOT NULL,
            attempts    INTEGER NOT NULL DEFAULT 0,
            next_run_at TEXT NOT NULL,
            last_error  TEXT,
            done        INTEGER NOT NULL DEFAULT 0,
            created_at  TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS processed_updates (
            update_id BIGINT PRIMARY KEY,
            processed_at TEXT NOT NULL
        )""",
        """CREATE TABLE IF NOT EXISTS idempotency_keys (
            key        TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        )""",
        f"""CREATE TABLE IF NOT EXISTS audit_log (
            id         {serial},
            actor_id   BIGINT,
            action     TEXT NOT NULL,
            target     TEXT,
            created_at TEXT NOT NULL
        )""",
        "CREATE INDEX IF NOT EXISTS idx_ref_referrer ON referrals(referrer_id, status)",
        "CREATE INDEX IF NOT EXISTS idx_users_code ON users(ref_code)",
        "CREATE INDEX IF NOT EXISTS idx_vpn_status ON vpn_configs(status, id)",
        "CREATE INDEX IF NOT EXISTS idx_vpn_owner ON vpn_configs(assigned_to)",
        "CREATE INDEX IF NOT EXISTS idx_bot_messages_user ON bot_messages(user_id)",
        "CREATE INDEX IF NOT EXISTS idx_events_unprocessed ON events(source, processed_at)",
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_req_waiting
            ON config_requests(user_id) WHERE status = 'waiting'""",
    )


def _seed_channels(conn) -> None:
    """Import ENV channels when the list is empty; admin edits then take over."""
    count = conn.execute("SELECT COUNT(*) AS c FROM channels").fetchone()["c"]
    if count:
        return
    for index, item in enumerate(config.CHANNELS):
        conn.execute(
            "INSERT INTO channels (chat_id, name, invite_link, position, created_at) "
            "VALUES (?, ?, ?, ?, ?) ON CONFLICT(chat_id) DO NOTHING",
            (item["chat_id"], item["name"], item.get("invite_link") or "", index, now()),
        )


def init_db() -> None:
    """Create tables, add new columns and seed channels when the list is empty."""
    if os.getenv("SKIP_DB_INIT", "").strip() in {"1", "true", "yes"}:
        return
    with get_conn() as conn:
        # No executescript(): each statement runs separately on every driver.
        for statement in _schema():
            conn.execute(statement)
        # Older SQLite files lack the new attribution/gate columns; add them
        # here so an existing local database keeps working after an upgrade.
        for column, ddl in (
            ("last_seen_at", "TEXT"),
            ("source", "TEXT DEFAULT 'bot'"),
            ("is_blocked", "INTEGER DEFAULT 0"),
            ("referrer_username", "TEXT"),
            ("pending_referrer_id", "BIGINT"),
            ("verified_at", "TEXT"),
            ("state", "TEXT DEFAULT 'new'"),
            ("state_updated_at", "TEXT"),
        ):
            _ensure_column(conn, "users", column, ddl)
        for table, column, ddl in (
            ("chat_placements", "title", "TEXT"),
            ("chat_placements", "chat_username", "TEXT"),
            ("chat_placements", "owner_telegram_id", "BIGINT"),
            ("chat_placements", "referral_code_owner", "TEXT"),
            ("chat_placements", "can_invite_users", "INTEGER DEFAULT 0"),
            ("chat_placements", "can_send_messages", "INTEGER DEFAULT 0"),
            ("chat_placements", "added_at", "TEXT"),
        ):
            _ensure_column(conn, table, column, ddl)
        _seed_channels(conn)


# --------------------------------------------------------------------------- users

def get_user(user_id: int):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
        return dict(row) if row else None


def get_user_by_ref_code(code: str):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE ref_code = ?", (code,)
        ).fetchone()
        return dict(row) if row else None


def create_user(user_id: int, username, first_name: str, ref_code: str) -> None:
    stamp = now()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO users "
            "(user_id, username, first_name, ref_code, created_at, last_seen_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(user_id) DO NOTHING",
            (user_id, username, first_name, ref_code, stamp, stamp),
        )


def touch_user(user_id: int, username, first_name: str) -> None:
    """Refresh the stored Telegram profile without touching attribution."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET username = COALESCE(?, username), "
            "first_name = COALESCE(?, first_name), last_seen_at = ? "
            "WHERE user_id = ?",
            (username, first_name, now(), user_id),
        )


def set_referrer(user_id: int, referrer_id: int) -> bool:
    """Attach a referrer only once (a returning user cannot be re-attributed)."""
    with get_conn() as conn:
        referrer = conn.execute(
            "SELECT username FROM users WHERE user_id = ?", (referrer_id,)
        ).fetchone()
        cur = conn.execute(
            "UPDATE users SET referrer_id = ?, referrer_username = COALESCE(referrer_username, ?) "
            "WHERE user_id = ? AND referrer_id IS NULL",
            (referrer_id, referrer["username"] if referrer else None, user_id),
        )
        return cur.rowcount > 0


def is_verified(user_id: int) -> bool:
    """Has the member finished the channel-membership gate at least once?"""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT verified_at FROM users WHERE user_id = ?", (user_id,)
        ).fetchone()
    return bool(row and row["verified_at"])


def set_pending_referrer(user_id: int, referrer_id: int | None) -> None:
    """Remember the invite link until membership is actually confirmed."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET pending_referrer_id = ? "
            "WHERE user_id = ? AND verified_at IS NULL",
            (referrer_id, user_id),
        )


def register_referral(user_id: int) -> Optional[dict]:
    """Credit an invite only on a member's FIRST successful verification.

    A returning member (somebody who already passed the gate, even with a
    different invite link) is never re-attributed. Returns the referrer row
    only when a brand-new referral was confirmed, so callers can notify them.
    """
    with get_conn() as conn:
        if not USE_POSTGRES:
            conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT verified_at, pending_referrer_id, username, first_name "
            "FROM users WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        if not row or row["verified_at"]:
            return None

        referrer_id = row["pending_referrer_id"]
        cur = conn.execute(
            "UPDATE users SET verified_at = ?, pending_referrer_id = NULL "
            "WHERE user_id = ? AND verified_at IS NULL",
            (now(), user_id),
        )
        if cur.rowcount != 1:
            return None

        referred_name = (
            f"@{row['username']}" if row["username"] else row["first_name"] or f"کاربر {user_id}"
        )
        referrer = None
        if referrer_id and int(referrer_id) != int(user_id):
            inviter = conn.execute(
                "SELECT user_id, username, first_name FROM users WHERE user_id = ?",
                (referrer_id,),
            ).fetchone()
            if inviter:
                conn.execute(
                    "UPDATE users SET referrer_id = COALESCE(referrer_id, ?), "
                    "referrer_username = COALESCE(referrer_username, ?) WHERE user_id = ?",
                    (referrer_id, inviter["username"], user_id),
                )
                conn.execute(
                    "INSERT INTO referrals (referrer_id, referred_id, status, created_at) "
                    "VALUES (?, ?, 'pending', ?) ON CONFLICT(referred_id) DO NOTHING",
                    (referrer_id, user_id, now()),
                )
                confirmed = conn.execute(
                    "UPDATE referrals SET status = 'confirmed', confirmed_at = ? "
                    "WHERE referred_id = ? AND status = 'pending'",
                    (now(), user_id),
                ).rowcount
                if confirmed:
                    referrer = dict(inviter)
        return {"referrer": referrer, "referred_name": referred_name}


# ----------------------------------------------------------------------- referrals

def add_referral(referrer_id: int, referred_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO referrals "
            "(referrer_id, referred_id, status, created_at) "
            "VALUES (?, ?, 'pending', ?) ON CONFLICT(referred_id) DO NOTHING",
            (referrer_id, referred_id, now()),
        )
        return cur.rowcount > 0


def get_referral(referred_id: int):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM referrals WHERE referred_id = ?", (referred_id,)
        ).fetchone()
        return dict(row) if row else None


def confirm_referral(referred_id: int) -> bool:
    """Move a pending referral to confirmed. Returns True only on first confirm."""
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE referrals SET status = 'confirmed', confirmed_at = ? "
            "WHERE referred_id = ? AND status = 'pending'",
            (now(), referred_id),
        )
        return cur.rowcount > 0


def list_referrals(referrer_id: int, status: Optional[str] = None, limit: int = 50):
    query = (
        "SELECT r.referred_id, r.status, r.created_at, r.confirmed_at, "
        "u.username, u.first_name "
        "FROM referrals r LEFT JOIN users u ON u.user_id = r.referred_id "
        "WHERE r.referrer_id = ?"
    )
    params: list = [referrer_id]
    if status in {"pending", "confirmed"}:
        query += " AND r.status = ?"
        params.append(status)
    query += " ORDER BY COALESCE(r.confirmed_at, r.created_at) DESC LIMIT ?"
    params.append(max(1, min(limit, 200)))
    with get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def get_stats(user_id: int) -> dict:
    with get_conn() as conn:
        confirmed = conn.execute(
            "SELECT COUNT(*) AS c FROM referrals "
            "WHERE referrer_id = ? AND status = 'confirmed'",
            (user_id,),
        ).fetchone()["c"]
        pending = conn.execute(
            "SELECT COUNT(*) AS c FROM referrals "
            "WHERE referrer_id = ? AND status = 'pending'",
            (user_id,),
        ).fetchone()["c"]
        rank = None
        if confirmed:
            rank = conn.execute(
                """
                SELECT COUNT(*) + 1 AS r FROM (
                    SELECT referrer_id, COUNT(*) AS c
                    FROM referrals
                    WHERE status = 'confirmed'
                    GROUP BY referrer_id
                ) AS ranked WHERE c > ?
                """,
                (confirmed,),
            ).fetchone()["r"]
        return {"confirmed": confirmed, "pending": pending, "rank": rank}


def get_top(limit: int = 10):
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT u.user_id, u.username, u.first_name, COUNT(*) AS cnt
            FROM referrals r
            JOIN users u ON u.user_id = r.referrer_id
            WHERE r.status = 'confirmed'
            GROUP BY u.user_id, u.username, u.first_name
            ORDER BY cnt DESC, MIN(r.confirmed_at) ASC
            LIMIT ?
            """,
            (max(1, min(limit, 100)),),
        ).fetchall()
        return [dict(r) for r in rows]


# ------------------------------------------------------------------------ admin

def overview() -> dict:
    """Aggregated numbers for the admin dashboard."""
    today = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).isoformat(timespec="seconds")
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat(
        timespec="seconds"
    )
    with get_conn() as conn:
        def one(sql: str, params=()) -> int:
            return conn.execute(sql, params).fetchone()[0]

        total_users = one("SELECT COUNT(*) FROM users")
        total_confirmed = one("SELECT COUNT(*) FROM referrals WHERE status = 'confirmed'")
        total_pending = one("SELECT COUNT(*) FROM referrals WHERE status = 'pending'")
        today_confirmed = one(
            "SELECT COUNT(*) FROM referrals WHERE status = 'confirmed' AND confirmed_at >= ?",
            (today,),
        )
        week_confirmed = one(
            "SELECT COUNT(*) FROM referrals WHERE status = 'confirmed' AND confirmed_at >= ?",
            (week_ago,),
        )
        new_users_today = one(
            "SELECT COUNT(*) FROM users WHERE created_at >= ?", (today,)
        )
        conversion = (
            round(total_confirmed * 100 / (total_confirmed + total_pending), 1)
            if (total_confirmed + total_pending)
            else 0.0
        )

    return {
        "total_users": total_users,
        "total_confirmed": total_confirmed,
        "total_pending": total_pending,
        "today_confirmed": today_confirmed,
        "week_confirmed": week_confirmed,
        "new_users_today": new_users_today,
        "conversion": conversion,
        "top": get_top(5),
        "daily": daily_confirmed(14),
    }


def daily_confirmed(days: int = 14):
    """Confirmed referrals per UTC day, oldest first, gaps filled with zero."""
    days = max(1, min(days, 90))
    start_day = datetime.now(timezone.utc).date() - timedelta(days=days - 1)
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT substr(confirmed_at, 1, 10) AS day, COUNT(*) AS c "
            "FROM referrals WHERE status = 'confirmed' AND confirmed_at IS NOT NULL "
            "GROUP BY day"
        ).fetchall()
    counts = {row["day"]: row["c"] for row in rows}
    series = []
    for offset in range(days):
        day = start_day + timedelta(days=offset)
        key = day.isoformat()
        series.append({"date": key, "count": counts.get(key, 0)})
    return series


def list_users(query: str = "", page: int = 1, page_size: int = 20):
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    where = ""
    params: list = []
    if query:
        like = f"%{query.strip()}%"
        where = (
            "WHERE CAST(u.user_id AS TEXT) LIKE ? OR u.username LIKE ? "
            "OR u.first_name LIKE ? OR u.ref_code LIKE ?"
        )
        params = [like] * 4
    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM users u {where}", params
        ).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT u.user_id, u.username, u.first_name, u.ref_code, u.created_at,
                   u.last_seen_at,
                   (SELECT COUNT(*) FROM referrals r
                     WHERE r.referrer_id = u.user_id AND r.status = 'confirmed') AS confirmed,
                   (SELECT COUNT(*) FROM referrals r
                     WHERE r.referrer_id = u.user_id AND r.status = 'pending') AS pending
            FROM users u {where}
            ORDER BY u.created_at DESC
            LIMIT ? OFFSET ?
            """,
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
    return {
        "items": [dict(r) for r in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
    }


def list_pending(limit: int = 30):
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT r.referred_id, r.referrer_id, r.created_at,
                   u.username, u.first_name,
                   o.username AS referrer_username, o.first_name AS referrer_name
            FROM referrals r
            LEFT JOIN users u ON u.user_id = r.referred_id
            LEFT JOIN users o ON o.user_id = r.referrer_id
            WHERE r.status = 'pending'
            ORDER BY r.created_at DESC
            LIMIT ?
            """,
            (max(1, min(limit, 200)),),
        ).fetchall()
        return [dict(r) for r in rows]


def admin_confirm(referred_id: int):
    """Manually confirm a pending referral. Returns the referrer id or None."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT referrer_id FROM referrals WHERE referred_id = ? AND status = 'pending'",
            (referred_id,),
        ).fetchone()
    if not row:
        return None
    return row["referrer_id"] if confirm_referral(referred_id) else None


# --------------------------------------------------------------------- settings

def get_setting(key: str, default=None):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )


# ---------------------------------------------------------------- vpn configs

CONFIG_SCHEMES = {
    "vless": "vless", "vmess": "vmess", "trojan": "trojan", "ss": "shadowsocks",
    "ssr": "shadowsocks", "hysteria": "hysteria", "hysteria2": "hysteria2",
    "hy2": "hysteria2", "tuic": "tuic", "wireguard": "wireguard",
    "wg": "wireguard", "socks": "socks", "http": "http", "https": "http",
}


def config_kind(uri: str) -> str:
    """Detect the client scheme of a sharing URI, or 'other' if unknown."""
    head, _, _ = uri.strip().partition("://")
    if not head:
        return "other"
    return CONFIG_SCHEMES.get(head.lower(), "other")


def is_valid_config_uri(uri: str) -> bool:
    text = uri.strip()
    head, sep, rest = text.partition("://")
    return bool(sep and head and rest and len(text) <= 4096 and " " not in head)


def add_configs(lines, points_cost: int = 0, label: str | None = None) -> dict:
    """Import sharing URIs (one per line). Duplicates and junk are skipped."""
    added, skipped, invalid = 0, 0, 0
    label = (label or "").strip() or None
    with get_conn() as conn:
        for raw in lines:
            uri = (raw or "").strip()
            if not uri:
                continue
            if not is_valid_config_uri(uri):
                invalid += 1
                continue
            kind = config_kind(uri)
            try:
                conn.execute(
                    """
                    INSERT INTO vpn_configs (uri, label, kind, points_cost, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (uri, label, kind, max(0, int(points_cost)), now()),
                )
                added += 1
            except _INTEGRITY_ERRORS:
                skipped += 1
    return {"added": added, "skipped": skipped, "invalid": invalid}


def stock_count() -> int:
    with get_conn() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM vpn_configs WHERE status = 'available'"
        ).fetchone()[0]


def _points_snapshot(conn, user_id: int):
    confirmed = conn.execute(
        "SELECT COUNT(*) FROM referrals WHERE referrer_id = ? AND status = 'confirmed'",
        (user_id,),
    ).fetchone()[0]
    spent = conn.execute(
        "SELECT COALESCE(SUM(spent_points), 0) FROM vpn_configs WHERE assigned_to = ?",
        (user_id,),
    ).fetchone()[0]
    owned = conn.execute(
        "SELECT COUNT(*) FROM vpn_configs WHERE assigned_to = ?", (user_id,)
    ).fetchone()[0]
    return confirmed, spent, owned


def _claims_today(conn, user_id: int) -> int:
    start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    return conn.execute(
        "SELECT COUNT(*) FROM vpn_configs WHERE assigned_to = ? AND assigned_at >= ?",
        (user_id, start.isoformat(timespec="seconds")),
    ).fetchone()[0]


def reward_state(user_id: int) -> dict:
    """Everything the UI needs: balance, price, stock, limits and history."""
    from . import config, settings

    cost = settings.config_cost()
    limit = settings.configs_per_day()
    trial = settings.trial_enabled()
    with get_conn() as conn:
        row = conn.execute("SELECT is_blocked FROM users WHERE user_id = ?", (user_id,)).fetchone()
        blocked = bool(row and row["is_blocked"])
        confirmed, spent, owned = _points_snapshot(conn, user_id)
        used_today = _claims_today(conn, user_id)
        waiting = conn.execute(
            "SELECT id, created_at FROM config_requests WHERE user_id = ? AND status = 'waiting'",
            (user_id,),
        ).fetchone()
        mine = conn.execute(
            """
            SELECT id, uri, label, kind, points_cost, spent_points, assigned_at
            FROM vpn_configs WHERE assigned_to = ? ORDER BY assigned_at DESC, id DESC
            """,
            (user_id,),
        ).fetchall()
        stock = conn.execute(
            "SELECT COUNT(*) FROM vpn_configs WHERE status = 'available'"
        ).fetchone()[0]
    balance = confirmed - spent
    free = bool(trial and owned == 0)
    price = 0 if free else cost
    if blocked:
        reason = "blocked"
    elif used_today >= limit:
        reason = "daily_limit"
    elif balance < price:
        reason = "insufficient"
    elif stock <= 0:
        reason = "out_of_stock"
    else:
        reason = "ok"
    return {
        "user_id": user_id,
        "confirmed": confirmed,
        "spent": spent,
        "balance": balance,
        "cost": cost,
        "price": price,
        "free": free,
        "trial_enabled": trial,
        "daily_limit": limit,
        "used_today": used_today,
        "remaining_today": max(0, limit - used_today),
        "stock": stock,
        "blocked": blocked,
        "can_claim": reason == "ok",
        "reason": reason,
        "waiting_request": dict(waiting) if waiting else None,
        "configs": [dict(item) for item in mine],
    }


def queue_request(user_id: int) -> bool:
    """Remember that a user is waiting for restock (one open request each)."""
    with get_conn() as conn:
        try:
            conn.execute(
                "INSERT INTO config_requests (user_id, created_at) VALUES (?, ?)",
                (user_id, now()),
            )
            return True
        except _INTEGRITY_ERRORS:
            return False


def claim_config(user_id: int) -> dict:
    """Hand out exactly one config, atomically, if the user earned it.

    Rules enforced here: the user must be allowed, have enough points, stay
    under the daily cap and a config must be in stock. Only one row is ever
    taken, so two parallel claims can never receive the same URI.
    """
    from . import settings

    cost = settings.config_cost()
    limit = settings.configs_per_day()
    trial = settings.trial_enabled()
    with get_conn() as conn:
        # Remote libSQL runs each statement over HTTP; the conditional UPDATE
        # below is what guarantees a config is handed out only once.
        if not USE_POSTGRES:
            conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT is_blocked FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row and row["is_blocked"]:
            return {"ok": False, "reason": "blocked"}
        confirmed, spent, owned = _points_snapshot(conn, user_id)
        balance = confirmed - spent
        free = bool(trial and owned == 0)
        price = 0 if free else cost
        if _claims_today(conn, user_id) >= limit:
            return {"ok": False, "reason": "daily_limit", "limit": limit, "balance": balance}
        used_today = _claims_today(conn, user_id)
        if balance < price:
            return {
                "ok": False, "reason": "insufficient", "balance": balance,
                "price": price, "remaining": price - balance,
            }
        # PostgreSQL: lock one candidate row so two parallel claims can never
        # take the same config. SQLite uses the conditional UPDATE below.
        lock = " FOR UPDATE SKIP LOCKED" if USE_POSTGRES else ""
        config_row = conn.execute(
            "SELECT id, uri, label, kind FROM vpn_configs "
            f"WHERE status = 'available' ORDER BY id LIMIT 1{lock}"
        ).fetchone()
        if config_row is None:
            try:
                conn.execute(
                    "INSERT INTO config_requests (user_id, created_at) VALUES (?, ?)",
                    (user_id, now()),
                )
            except _INTEGRITY_ERRORS:
                pass
            return {"ok": False, "reason": "out_of_stock", "balance": balance, "queued": True}
        changed = conn.execute(
            """
            UPDATE vpn_configs
               SET status = 'assigned', assigned_to = ?, assigned_at = ?, spent_points = ?
             WHERE id = ? AND status = 'available'
            """,
            (user_id, now(), price, config_row["id"]),
        ).rowcount
        if changed != 1:
            return {"ok": False, "reason": "out_of_stock", "balance": balance}
        conn.execute(
            "UPDATE config_requests SET status = 'fulfilled', resolved_at = ? "
            "WHERE user_id = ? AND status = 'waiting'",
            (now(), user_id),
        )
    return {
        "ok": True,
        "config": dict(config_row),
        "price": price,
        "free": free,
        "balance": balance - price,
        "cost": cost,
        "remaining_today": max(0, limit - used_today - 1),
    }


def list_configs(status: str | None = None, query: str = "", page: int = 1,
                 page_size: int = 20) -> dict:
    where, params = [], []
    if status in {"available", "assigned", "disabled"}:
        where.append("c.status = ?")
        params.append(status)
    if query:
        where.append("(c.uri LIKE ? OR c.label LIKE ? OR u.username LIKE ?)")
        params.extend([f"%{query}%"] * 2 + [f"%{query}%"])
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    with get_conn() as conn:
        total = conn.execute(
            f"SELECT COUNT(*) FROM vpn_configs c LEFT JOIN users u ON u.user_id = c.assigned_to {clause}",
            params,
        ).fetchone()[0]
        rows = conn.execute(
            f"""
            SELECT c.id, c.uri, c.label, c.kind, c.points_cost, c.spent_points, c.status,
                   c.assigned_to, c.assigned_at, c.created_at,
                   u.username AS owner_username, u.first_name AS owner_name
              FROM vpn_configs c
              LEFT JOIN users u ON u.user_id = c.assigned_to
              {clause}
             ORDER BY c.id DESC LIMIT ? OFFSET ?
            """,
            [*params, page_size, (page - 1) * page_size],
        ).fetchall()
    items = []
    for r in rows:
        item = dict(r)
        item["uri_masked"] = _mask_uri(item["uri"])
        item.pop("uri", None)
        items.append(item)
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
    }


def _mask_uri(uri: str) -> str:
    """Hide the secret part so inventory lists are safe to look at."""
    head, sep, rest = uri.partition("://")
    if not sep:
        return "•••"
    ident = rest.split("@")[0].split("?")[0]
    tail = rest[len(ident):]
    return f"{head}://{ident[:3]}…{tail.split('?')[0][:14]}…"


def set_config_status(config_id: int, action: str) -> bool:
    """Disable an unused config or put it back in stock."""
    with get_conn() as conn:
        if action == "disable":
            return conn.execute(
                "UPDATE vpn_configs SET status = 'disabled' WHERE id = ? AND status = 'available'",
                (config_id,),
            ).rowcount == 1
        if action == "restore":
            return conn.execute(
                "UPDATE vpn_configs SET status = 'available' WHERE id = ? AND status = 'disabled'",
                (config_id,),
            ).rowcount == 1
    return False


def delete_config(config_id: int) -> bool:
    """Only configs nobody owns yet can be deleted."""
    with get_conn() as conn:
        return conn.execute(
            "DELETE FROM vpn_configs WHERE id = ? AND status != 'assigned'", (config_id,)
        ).rowcount == 1


def waiting_requests(limit: int = 50):
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT r.id, r.user_id, r.created_at, u.username, u.first_name
              FROM config_requests r
              LEFT JOIN users u ON u.user_id = r.user_id
             WHERE r.status = 'waiting'
             ORDER BY r.created_at ASC LIMIT ?
            """,
            (max(1, min(limit, 200)),),
        ).fetchall()
        return [dict(r) for r in rows]


def cancel_request(request_id: int) -> bool:
    with get_conn() as conn:
        return conn.execute(
            "UPDATE config_requests SET status = 'cancelled', resolved_at = ? "
            "WHERE id = ? AND status = 'waiting'",
            (now(), request_id),
        ).rowcount == 1


def config_stats() -> dict:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS total FROM vpn_configs GROUP BY status"
        ).fetchall()
        waiting = conn.execute(
            "SELECT COUNT(*) FROM config_requests WHERE status = 'waiting'"
        ).fetchone()[0]
    stats = {"available": 0, "assigned": 0, "disabled": 0}
    for row in rows:
        stats[row["status"]] = row["total"]
    stats["waiting"] = waiting
    return stats


def set_blocked(user_id: int, blocked: bool) -> bool:
    with get_conn() as conn:
        return conn.execute(
            "UPDATE users SET is_blocked = ? WHERE user_id = ?",
            (1 if blocked else 0, user_id),
        ).rowcount == 1

def fulfill_request(request_id: int) -> dict:
    """Give a waiting member their config once stock is back."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT user_id FROM config_requests WHERE id = ? AND status = 'waiting'",
            (request_id,),
        ).fetchone()
    if row is None:
        return {"ok": False, "reason": "missing"}
    return claim_config(row["user_id"])


# ----------------------------------------------------------- channels & gate

def list_channels() -> list[dict]:
    """Admin-editable membership channels, in display order."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT chat_id, name, invite_link, position FROM channels "
            "ORDER BY position, id"
        ).fetchall()
        return [dict(row) for row in rows]


def replace_channels(channels: list[dict]) -> list[dict]:
    """Overwrite the whole channel list (called from the admin panel)."""
    with get_conn() as conn:
        if not USE_POSTGRES:
            conn.execute("BEGIN IMMEDIATE")
        conn.execute("DELETE FROM channels")
        for index, item in enumerate(channels):
            conn.execute(
                "INSERT INTO channels (chat_id, name, invite_link, position, created_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(chat_id) DO NOTHING",
                (
                    str(item["chat_id"]).strip(),
                    str(item.get("name") or item["chat_id"]).strip(),
                    str(item.get("invite_link") or "").strip(),
                    int(item.get("position", index)),
                    now(),
                ),
            )
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('channels_seeded', '1') "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value"
        )
    return list_channels()


def add_bot_message(user_id: int, chat_id: int, message_id: int) -> None:
    """Remember a gate message so it can be removed after verification."""
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO bot_messages (user_id, chat_id, message_id, created_at) "
            "VALUES (?, ?, ?, ?)",
            (user_id, chat_id, message_id, now()),
        )


def list_bot_messages(user_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT chat_id, message_id FROM bot_messages WHERE user_id = ? ORDER BY id",
            (user_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def clear_bot_messages(user_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM bot_messages WHERE user_id = ?", (user_id,))


# --------------------------------------------------------- group placements

def record_placement(chat_id: int, chat_type: str, added_by: int,
                     adder_is_owner: bool, message_id: int | None = None,
                     title: str = "", chat_username: str = "",
                     can_invite_users: bool = False,
                     can_send_messages: bool = False,
                     owner_ref_code: str = "") -> None:
    """Atomically remember ownership, permissions and the editable message."""
    stamp = now()
    with get_conn() as conn:
        if not USE_POSTGRES:
            conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO chat_placements "
            "(chat_id, chat_type, title, chat_username, added_by, adder_is_owner, "
            "owner_telegram_id, referral_code_owner, can_invite_users, "
            "can_send_messages, message_id, created_at, added_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET "
            "chat_type = excluded.chat_type, title = excluded.title, "
            "chat_username = excluded.chat_username, added_by = excluded.added_by, "
            "adder_is_owner = excluded.adder_is_owner, "
            "owner_telegram_id = excluded.owner_telegram_id, "
            "referral_code_owner = excluded.referral_code_owner, "
            "can_invite_users = excluded.can_invite_users, "
            "can_send_messages = excluded.can_send_messages, "
            "message_id = COALESCE(excluded.message_id, chat_placements.message_id), "
            "added_at = COALESCE(chat_placements.added_at, excluded.added_at)",
            (
                chat_id, chat_type, title or None, chat_username or None,
                added_by, int(bool(adder_is_owner)),
                added_by if adder_is_owner else None, owner_ref_code or None,
                int(bool(can_invite_users)), int(bool(can_send_messages)),
                message_id, stamp, stamp,
            ),
        )


def update_chat_owner(chat_id: int, owner_id: int, ref_code: str) -> None:
    """A new creator changes the referral used for future welcome messages."""
    with get_conn() as conn:
        conn.execute(
            "UPDATE chat_placements SET adder_is_owner = 1, owner_telegram_id = ?, "
            "referral_code_owner = ? WHERE chat_id = ?",
            (owner_id, ref_code, chat_id),
        )


def get_placement(chat_id: int):
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM chat_placements WHERE chat_id = ?", (chat_id,)
        ).fetchone()
        return dict(row) if row else None


def mark_promoted(chat_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE chat_placements SET promoted = 1, promoted_at = ? "
            "WHERE chat_id = ? AND promoted = 0",
            (now(), chat_id),
        )
        return cur.rowcount > 0


def clear_placement_message(chat_id: int) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE chat_placements SET message_id = NULL WHERE chat_id = ?", (chat_id,)
        )


def has_welcome(chat_id: int, user_id: int) -> bool:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT 1 FROM welcome_log WHERE chat_id = ? AND user_id = ?",
            (chat_id, user_id),
        ).fetchone()
        return row is not None


def log_welcome(chat_id: int, user_id: int, message_id: int) -> bool:
    """Return True only for the first welcome (dedup across handlers)."""
    with get_conn() as conn:
        try:
            conn.execute(
                "INSERT INTO welcome_log (chat_id, user_id, message_id, created_at) "
                "VALUES (?, ?, ?, ?)",
                (chat_id, user_id, message_id, now()),
            )
            return True
        except _INTEGRITY_ERRORS:
            return False


# ------------------------------------------------------------- event stream

def publish_event(event_type: str, payload: dict | None = None, source: str = "bot") -> int:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO events (event_type, source, payload, created_at) VALUES (?, ?, ?, ?)",
            (event_type, source, json.dumps(payload or {}, separators=(",", ":")), now()),
        )
        return int(cur.lastrowid or 0)


def fetch_events(since_id: int = 0, limit: int = 50) -> list[dict]:
    limit = max(1, min(limit, 200))
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, event_type, source, payload, created_at FROM events "
            "WHERE id > ? ORDER BY id LIMIT ?",
            (since_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]


def fetch_unprocessed_events(source: str = "web", limit: int = 50) -> list[dict]:
    """Events written by the other process that still need local processing."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, event_type, payload FROM events "
            "WHERE source = ? AND processed_at IS NULL ORDER BY id LIMIT ?",
            (source, max(1, min(limit, 200))),
        ).fetchall()
        return [dict(row) for row in rows]


def mark_event_processed(event_id: int) -> bool:
    with get_conn() as conn:
        return conn.execute(
            "UPDATE events SET processed_at = ? WHERE id = ? AND processed_at IS NULL",
            (now(), event_id),
        ).rowcount == 1


def remember_nonce(nonce: str, ttl_seconds: int) -> bool:
    """Store a one-time nonce; False means it was already used (replay)."""
    expires = (datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds)).isoformat(
        timespec="seconds"
    )
    with get_conn() as conn:
        try:
            conn.execute(
                "INSERT INTO nonces (nonce, created_at) VALUES (?, ?)", (nonce, expires)
            )
            return True
        except _INTEGRITY_ERRORS:
            return False


def prune_expired_nonces() -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM nonces WHERE created_at < ?", (now(),))


# ------------------------------------------------- idempotency & state

def claim_update(update_id: int) -> bool:
    """True only for a Telegram update that was never processed before."""
    with get_conn() as conn:
        try:
            conn.execute(
                "INSERT INTO processed_updates (update_id, processed_at) VALUES (?, ?)",
                (update_id, now()),
            )
            return True
        except _INTEGRITY_ERRORS:
            return False


def claim_idempotency_key(key: str) -> bool:
    with get_conn() as conn:
        try:
            conn.execute(
                "INSERT INTO idempotency_keys (key, created_at) VALUES (?, ?)",
                (key, now()),
            )
            return True
        except _INTEGRITY_ERRORS:
            return False


def set_user_state(user_id: int, state: str) -> None:
    allowed = {"new", "pending", "validated", "credited", "config_delivered"}
    if state not in allowed:
        raise ValueError("invalid user state")
    with get_conn() as conn:
        conn.execute(
            "UPDATE users SET state = ?, state_updated_at = ? WHERE user_id = ?",
            (state, now(), user_id),
        )


def record_membership_check(user_id: int, chat_id: str, joined: bool) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO membership_checks (user_id, chat_id, status, checked_at) "
            "VALUES (?, ?, ?, ?)",
            (user_id, str(chat_id), "member" if joined else "not_member", now()),
        )


def audit(actor_id: int | None, action: str, target: str = "") -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO audit_log (actor_id, action, target, created_at) VALUES (?, ?, ?, ?)",
            (actor_id, action, target, now()),
        )


# ---------------------------------------------------------- retry queue

def queue_retry(job_type: str, payload: dict, delay: float = 1.0) -> int:
    next_run = (
        datetime.now(timezone.utc) + timedelta(seconds=max(0.5, delay))
    ).isoformat(timespec="seconds")
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO retry_queue (job_type, payload, next_run_at, created_at) "
            "VALUES (?, ?, ?, ?)",
            (job_type, json.dumps(payload, separators=(",", ":")), next_run, now()),
        )
        return int(cur.lastrowid or 0)


def fetch_due_retries(limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, job_type, payload, attempts FROM retry_queue "
            "WHERE done = 0 AND next_run_at <= ? ORDER BY id LIMIT ?",
            (now(), max(1, min(limit, 100))),
        ).fetchall()
        return [dict(row) for row in rows]


def finish_retry(retry_id: int, error: str | None = None, max_attempts: int = 6) -> bool:
    """Mark done on success, otherwise schedule exponential backoff."""
    with get_conn() as conn:
        row = conn.execute(
            "SELECT attempts FROM retry_queue WHERE id = ? AND done = 0", (retry_id,)
        ).fetchone()
        if not row:
            return False
        attempts = int(row["attempts"]) + 1
        if error is None or attempts >= max_attempts:
            conn.execute(
                "UPDATE retry_queue SET done = 1, attempts = ?, last_error = ? WHERE id = ?",
                (attempts, error or "", retry_id),
            )
            return True
        delay = min(3600, 2 ** attempts)
        next_run = (
            datetime.now(timezone.utc) + timedelta(seconds=delay)
        ).isoformat(timespec="seconds")
        conn.execute(
            "UPDATE retry_queue SET attempts = ?, next_run_at = ?, last_error = ? WHERE id = ?",
            (attempts, next_run, error[:500], retry_id),
        )
        return False

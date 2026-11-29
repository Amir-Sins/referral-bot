"""SQLite storage layer, with optional remote libSQL/Turso for serverless."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Optional

from .config import DB_PATH

# On Vercel the filesystem is ephemeral, so the web app uses a remote
# SQLite-compatible database (Turso). Local runs keep using data/bot.db.
REMOTE_URL = os.getenv("TURSO_DATABASE_URL", "").strip()
REMOTE_TOKEN = os.getenv("TURSO_AUTH_TOKEN", "").strip()
USE_REMOTE = bool(REMOTE_URL and REMOTE_TOKEN)

try:  # only installed in serverless deployments
    import libsql as _libsql
    _INTEGRITY_ERRORS = (
        sqlite3.IntegrityError,
        getattr(_libsql, "IntegrityError", sqlite3.IntegrityError),
    )
except Exception:  # pragma: no cover - depends on optional dependency
    _libsql = None
    _INTEGRITY_ERRORS = (sqlite3.IntegrityError,)


class _Row(dict):
    """Mapping-style row that also supports integer indexing."""

    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class _Cursor:
    """Adapt a libSQL cursor to the sqlite3.Row interface used below."""

    def __init__(self, cursor):
        self._cursor = cursor

    def _wrap(self, row):
        names = [column[0] for column in (self._cursor.description or [])]
        return _Row(zip(names, row))

    def execute(self, sql, params=()):
        self._cursor.execute(sql, params)
        return self

    def executemany(self, sql, seq):
        self._cursor.executemany(sql, seq)
        return self

    def fetchone(self):
        row = self._cursor.fetchone()
        return self._wrap(row) if row is not None else None

    def fetchall(self):
        return [self._wrap(row) for row in self._cursor.fetchall()]

    @property
    def rowcount(self):
        return self._cursor.rowcount

    @property
    def lastrowid(self):
        return self._cursor.lastrowid


class _Connection:
    """Minimal sqlite3-compatible facade over a remote libSQL connection."""

    def __init__(self, connection):
        self._connection = connection

    def execute(self, sql, params=()):
        return _Cursor(self._connection.execute(sql, params))

    def cursor(self):
        return _Cursor(self._connection.cursor())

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
    if USE_REMOTE:
        if _libsql is None:  # pragma: no cover - misconfigured deployment
            raise RuntimeError("libsql is required when TURSO_DATABASE_URL is set")
        raw = _libsql.connect(database=REMOTE_URL, auth_token=REMOTE_TOKEN)
        conn = _Connection(raw)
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
    """Add a column to older local databases; remote tables are created whole."""
    try:
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    except Exception:  # pragma: no cover - remote driver without PRAGMA support
        return
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS users (
        user_id       INTEGER PRIMARY KEY,
        username      TEXT,
        first_name    TEXT,
        ref_code      TEXT NOT NULL UNIQUE,
        referrer_id   INTEGER,
        created_at    TEXT NOT NULL,
        last_seen_at  TEXT,
        source        TEXT DEFAULT 'bot',
        is_blocked    INTEGER DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS referrals (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        referrer_id  INTEGER NOT NULL,
        referred_id  INTEGER NOT NULL UNIQUE,
        status       TEXT NOT NULL DEFAULT 'pending',
        created_at   TEXT NOT NULL,
        confirmed_at TEXT
    )""",
    """CREATE TABLE IF NOT EXISTS settings (
        key   TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS vpn_configs (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        uri          TEXT NOT NULL UNIQUE,
        label        TEXT,
        kind         TEXT NOT NULL DEFAULT 'other',
        points_cost  INTEGER NOT NULL DEFAULT 0,
        spent_points INTEGER NOT NULL DEFAULT 0,
        status       TEXT NOT NULL DEFAULT 'available',
        assigned_to  INTEGER,
        assigned_at  TEXT,
        created_at   TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS config_requests (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id     INTEGER NOT NULL,
        status      TEXT NOT NULL DEFAULT 'waiting',
        created_at  TEXT NOT NULL,
        resolved_at TEXT
    )""",
    "CREATE INDEX IF NOT EXISTS idx_ref_referrer ON referrals(referrer_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_users_code ON users(ref_code)",
    "CREATE INDEX IF NOT EXISTS idx_vpn_status ON vpn_configs(status, id)",
    "CREATE INDEX IF NOT EXISTS idx_vpn_owner ON vpn_configs(assigned_to)",
    """CREATE UNIQUE INDEX IF NOT EXISTS idx_req_waiting
        ON config_requests(user_id) WHERE status = 'waiting'""",
)


def init_db() -> None:
    """Create tables and indexes if they do not exist yet."""
    if os.getenv("SKIP_DB_INIT", "").strip() in {"1", "true", "yes"}:
        return
    with get_conn() as conn:
        # libSQL has no executescript(); run each statement separately.
        for statement in _SCHEMA:
            conn.execute(statement)
        if not USE_REMOTE:
            _ensure_column(conn, "users", "last_seen_at", "TEXT")
            _ensure_column(conn, "users", "source", "TEXT DEFAULT 'bot'")
            _ensure_column(conn, "users", "is_blocked", "INTEGER DEFAULT 0")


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
            "INSERT OR IGNORE INTO users "
            "(user_id, username, first_name, ref_code, created_at, last_seen_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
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
        cur = conn.execute(
            "UPDATE users SET referrer_id = ? "
            "WHERE user_id = ? AND referrer_id IS NULL",
            (referrer_id, user_id),
        )
        return cur.rowcount > 0


# ----------------------------------------------------------------------- referrals

def add_referral(referrer_id: int, referred_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO referrals "
            "(referrer_id, referred_id, status, created_at) "
            "VALUES (?, ?, 'pending', ?)",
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
                ) WHERE c > ?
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
            GROUP BY r.referrer_id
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
        if not USE_REMOTE:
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
        config_row = conn.execute(
            "SELECT id, uri, label, kind FROM vpn_configs "
            "WHERE status = 'available' ORDER BY id LIMIT 1"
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

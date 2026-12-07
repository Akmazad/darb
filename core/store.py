"""Where accounts and practice history live.

SQLiteStore   a local file (default). Fine on your own machine; on Streamlit Community Cloud it resets when the app restarts.
SupabaseStore a free hosted Postgres (supabase.com) over its REST API. Use this for a deployment that keeps progress.
Both expose the same five methods. Passwords are never stored, only salted PBKDF2 hashes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

import requests

USERNAME = re.compile(r"^[a-z0-9._-]{3,24}$")
ATTEMPT_FIELDS = ("scene_id", "title", "category", "custom", "missions_done", "missions_total", "overall", "points",
                  "spoken", "turns", "words", "created")


class StoreError(Exception):
    pass


# ---------------------------------------------------------------- passwords


def hash_password(password: str, salt: str | None = None) -> tuple[str, str]:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200_000).hex()
    return salt, digest


def check_password(password: str, salt: str, digest: str) -> bool:
    if not salt or not digest:  # accounts made with Google sign-in have no password
        return False
    try:
        return hmac.compare_digest(hash_password(password, salt)[1], digest)
    except (ValueError, TypeError):  # a damaged salt
        return False


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- SQLite


class SQLiteStore:
    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock, self._db:
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY, display TEXT, salt TEXT, pw_hash TEXT, created TEXT,
                    profile TEXT DEFAULT '{}', custom TEXT DEFAULT '{}');
                CREATE TABLE IF NOT EXISTS attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, scene_id TEXT, title TEXT, category TEXT,
                    custom INTEGER, missions_done INTEGER, missions_total INTEGER, overall INTEGER, points INTEGER,
                    spoken INTEGER, turns INTEGER, words INTEGER, created TEXT);
                CREATE INDEX IF NOT EXISTS attempts_user ON attempts(username);
            """)

    def _run(self, sql: str, args: tuple = (), write: bool = False) -> list[sqlite3.Row]:
        try:
            with self._lock:
                if write:
                    with self._db:
                        self._db.execute(sql, args)
                    return []
                return self._db.execute(sql, args).fetchall()
        except sqlite3.IntegrityError as exc:
            raise StoreError("taken") from exc
        except sqlite3.Error as exc:  # locked, read-only, disk full, damaged file
            raise StoreError("offline") from exc

    def get_user(self, username: str) -> dict | None:
        rows = self._run("SELECT * FROM users WHERE username = ?", (username,))
        return dict(rows[0]) if rows else None

    def create_user(self, username: str, display: str, salt: str, pw_hash: str) -> None:
        self._run("INSERT INTO users (username, display, salt, pw_hash, created) VALUES (?, ?, ?, ?, ?)",
                  (username, display, salt, pw_hash, now_iso()), write=True)

    def update_user(self, username: str, **fields) -> None:
        cols = [c for c in fields if c in ("display", "profile", "custom")]
        if cols:
            self._run(f"UPDATE users SET {', '.join(c + ' = ?' for c in cols)} WHERE username = ?",
                      (*[fields[c] for c in cols], username), write=True)

    def add_attempt(self, username: str, attempt: dict) -> None:
        self._run(f"INSERT INTO attempts (username, {', '.join(ATTEMPT_FIELDS)}) VALUES (?{', ?' * len(ATTEMPT_FIELDS)})",
                  (username, *[attempt.get(f) for f in ATTEMPT_FIELDS]), write=True)

    def attempts(self, username: str) -> list[dict]:
        rows = self._run("SELECT * FROM attempts WHERE username = ? ORDER BY created, id", (username,))
        return [{k: r[k] for k in ATTEMPT_FIELDS} for r in rows]


# ---------------------------------------------------------------- Supabase (PostgREST)


class SupabaseStore:
    """Same tables as SQLiteStore, created with the SQL in the README. Use the service-role key: it stays on the server."""

    def __init__(self, url: str, key: str, timeout: float = 15.0):
        self.base = url.rstrip("/") + "/rest/v1"
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        self.timeout = timeout

    def _call(self, method: str, table: str, params: dict | None = None, body=None, prefer: str = "") -> requests.Response:
        headers = dict(self.headers, **({"Prefer": prefer} if prefer else {}))
        try:
            r = requests.request(method, f"{self.base}/{table}", params=params, json=body, headers=headers, timeout=self.timeout)
        except requests.RequestException as exc:
            raise StoreError("offline") from exc
        if r.status_code == 409:
            raise StoreError("taken")
        if r.status_code >= 400:
            raise StoreError(f"http_{r.status_code}")
        return r

    def _rows(self, r: requests.Response) -> list[dict]:
        try:
            rows = r.json()
        except ValueError as exc:
            raise StoreError("bad_response") from exc
        if not isinstance(rows, list):
            raise StoreError("bad_response")
        return [row for row in rows if isinstance(row, dict)]

    def get_user(self, username: str) -> dict | None:
        rows = self._rows(self._call("GET", "users", {"username": f"eq.{username}", "select": "*"}))
        return rows[0] if rows else None

    def create_user(self, username: str, display: str, salt: str, pw_hash: str) -> None:
        self._call("POST", "users", body={"username": username, "display": display, "salt": salt, "pw_hash": pw_hash,
                                          "created": now_iso(), "profile": "{}", "custom": "{}"}, prefer="return=minimal")

    def update_user(self, username: str, **fields) -> None:
        body = {c: fields[c] for c in fields if c in ("display", "profile", "custom")}
        if body:
            self._call("PATCH", "users", {"username": f"eq.{username}"}, body, prefer="return=minimal")

    def add_attempt(self, username: str, attempt: dict) -> None:
        self._call("POST", "attempts", body={"username": username, **{f: attempt.get(f) for f in ATTEMPT_FIELDS}},
                   prefer="return=minimal")

    def attempts(self, username: str) -> list[dict]:
        rows = self._rows(self._call("GET", "attempts", {"username": f"eq.{username}", "select": ",".join(ATTEMPT_FIELDS),
                                                         "order": "created.asc,id.asc"}))
        return [{k: r.get(k) for k in ATTEMPT_FIELDS} for r in rows]


def open_store(supabase_url: str = "", supabase_key: str = "", sqlite_path: str | Path = "data/darb.db"):
    if supabase_url and supabase_key:
        return SupabaseStore(supabase_url, supabase_key)
    try:
        return SQLiteStore(os.environ.get("DARB_DB") or sqlite_path)
    except (OSError, sqlite3.Error):
        # A read-only or full disk: keep the app usable, with accounts kept in memory until the server restarts.
        return SQLiteStore(":memory:")


def dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)

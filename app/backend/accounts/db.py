"""帳號資料庫：`USER_DATA_DIR/accounts.sqlite`。

- 與 data_cache 分開放：快取可以刪掉重建，這份是使用者資料，刪掉就沒了。
- 每次操作各自開連線（FastAPI 同步端點跑在 threadpool，連線不可跨執行緒共用）；
  `connect()` 正常離開時提交，有例外時整筆復原。
- 密碼只存 scrypt 雜湊、session 只存 token 的 SHA-256；不存 IP，也不存完整的 User-Agent。
- 所有 `*_at` 都是毫秒（與 JavaScript 的 Date.now() 相同）。
"""
from __future__ import annotations

import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from app.backend import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT NOT NULL,
    username_key  TEXT NOT NULL UNIQUE,
    display_name  TEXT NOT NULL,
    pw_hash       TEXT NOT NULL,
    recovery_hash TEXT NOT NULL,
    created_at    INTEGER NOT NULL,
    pw_changed_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id           INTEGER PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash   TEXT NOT NULL UNIQUE,
    device       TEXT NOT NULL,
    remember     INTEGER NOT NULL,
    created_at   INTEGER NOT NULL,
    last_seen_at INTEGER NOT NULL,
    expires_at   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
CREATE TABLE IF NOT EXISTS items (
    id       INTEGER PRIMARY KEY,
    user_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind     TEXT NOT NULL CHECK (kind IN ('paper', 'author', 'category', 'search')),
    key      TEXT NOT NULL,
    row      INTEGER,
    label    TEXT NOT NULL,
    note     TEXT NOT NULL DEFAULT '',
    saved_at INTEGER NOT NULL,
    UNIQUE (user_id, kind, key)
);
CREATE TABLE IF NOT EXISTS lists (
    id         INTEGER PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name       TEXT NOT NULL,
    name_key   TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    UNIQUE (user_id, name_key)
);
CREATE TABLE IF NOT EXISTS list_items (
    list_id INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    PRIMARY KEY (list_id, item_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS list_items_item ON list_items(item_id);
"""

_ready: set[str] = set()
_lock = threading.Lock()


def now_ms() -> int:
    return int(time.time() * 1000)


def db_path() -> Path:
    return Path(config.USER_DATA_DIR) / "accounts.sqlite"


def _prepare(path: Path) -> None:
    if str(path) in _ready and path.exists():
        return
    with _lock:
        if str(path) in _ready and path.exists():
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=30)
        try:
            conn.execute("PRAGMA journal_mode = WAL")      # 讀取不會被另一個請求的寫入擋住
            conn.executescript(SCHEMA)
        finally:
            conn.close()
        _ready.add(str(path))


@contextmanager
def connect(write: bool = False):
    """一次交易。會寫入時用 write=True：一開始就取得寫入鎖，「先查再寫」之間不會被別的請求插入。"""
    path = db_path()
    _prepare(path)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")
    finally:
        conn.close()

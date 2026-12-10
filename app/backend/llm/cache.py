"""LLM 快取（SQLite）與 token 用量紀錄（JSONL）。

- 快取：`DATA_CACHE_DIR/llm_cache.sqlite`，鍵 = sha256(endpoint, model, 正規化 JSON 輸入)。
  同樣的輸入不重複計費，離線模式（DEMO_OFFLINE=1）只讀這份快取，demo 可完整重播。
- 用量：`DATA_CACHE_DIR/llm_usage.jsonl`，每次實際呼叫 API 一行；只記 token 數與狀態，
  **不記 prompt、不記 key**。

每次操作各自開 SQLite 連線（FastAPI 同步端點跑在 threadpool，連線不可跨執行緒共用）。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS llm_cache (
    key TEXT PRIMARY KEY,
    endpoint TEXT NOT NULL,
    model TEXT NOT NULL,
    input_json TEXT NOT NULL,
    output_json TEXT NOT NULL,
    created_at TEXT NOT NULL
)
"""


def canonical_json(obj) -> str:
    """正規化 JSON：鍵排序、無多餘空白、保留非 ASCII 字元。同樣的輸入一定得到同樣的字串。"""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def cache_key(endpoint: str, model: str, payload: dict) -> str:
    """快取鍵 = sha256(canonical JSON of {endpoint, model, input})。"""
    raw = canonical_json({"endpoint": endpoint, "model": model, "input": payload})
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class LLMCache:
    """以 sha256 鍵存放 LLM 的驗證後輸出（dict）。"""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._init_lock = threading.Lock()
        self._ready = False

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=30)
        if not self._ready:
            with self._init_lock:
                if not self._ready:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    conn.execute(SCHEMA)
                    conn.commit()
                    self._ready = True
        return conn

    def get(self, key: str) -> dict | None:
        """命中回傳 dict；沒有這筆或檔案不存在回 None（離線模式下不會建立新檔）。"""
        if not self._ready and not self.path.exists():
            return None
        conn = self._connect()
        try:
            row = conn.execute("SELECT output_json FROM llm_cache WHERE key = ?", (key,)).fetchone()
        finally:
            conn.close()
        return json.loads(row[0]) if row else None

    def put(self, key: str, endpoint: str, model: str, payload: dict, output: dict) -> None:
        conn = self._connect()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO llm_cache (key, endpoint, model, input_json, output_json, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (key, endpoint, model, canonical_json(payload), canonical_json(output), _now()),
            )
            conn.commit()
        finally:
            conn.close()

    def count(self) -> int:
        if not self.path.exists():
            return 0
        conn = self._connect()
        try:
            return int(conn.execute("SELECT COUNT(*) FROM llm_cache").fetchone()[0])
        finally:
            conn.close()


class UsageLog:
    """把每次 API 呼叫的 token 用量附加到 JSONL（不含 prompt 與 key）。"""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._lock = threading.Lock()

    def write(self, record: dict) -> None:
        rec = {"ts": _now(), **record}
        line = json.dumps(rec, ensure_ascii=False)
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")

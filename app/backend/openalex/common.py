"""OpenAlex 離線表的共用工具：資料表結構、路徑與 row 清單的讀取。

規格見 docs/contracts/part-d.md「OpenAlex 離線表」。
"""
import json
import sqlite3
from pathlib import Path

import numpy as np

from app.backend import config

DB_NAME = "openalex.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS works(
    row INTEGER PRIMARY KEY,
    arxiv_id TEXT,
    status TEXT,
    openalex_id TEXT,
    doi TEXT,
    pub_year INT,
    type TEXT,
    cited_by_count INT,
    oa_percentile REAL,
    authors_json TEXT,
    refs_json TEXT,
    fetched_at TEXT
);
CREATE INDEX IF NOT EXISTS works_status ON works(status);
"""

COLUMNS = ("row", "arxiv_id", "status", "openalex_id", "doi", "pub_year", "type",
           "cited_by_count", "oa_percentile", "authors_json", "refs_json", "fetched_at")


def cache_dir() -> Path:
    """呼叫當下的 DATA_CACHE_DIR（測試會 monkeypatch config，所以不在 import 時固定）。"""
    return Path(config.DATA_CACHE_DIR)


def default_db_path() -> Path:
    return cache_dir() / DB_NAME


def open_rw(path: Path) -> sqlite3.Connection:
    """開啟可寫連線並建表；用 WAL，讓後端在抓取期間仍可讀。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.executescript(SCHEMA)
    return con


def open_ro(path: Path) -> sqlite3.Connection | None:
    """唯讀連線；檔案不存在回 None（不建立空檔）。"""
    if not path.exists():
        return None
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)


def load_arxiv_ids(cdir: Path | None = None) -> list[str]:
    """row → arXiv id（arxiv_ids.txt 每行一筆）。"""
    text = ((cdir or cache_dir()) / "arxiv_ids.txt").read_text(encoding="utf-8")
    return text.split("\n")[:-1] if text.endswith("\n") else text.split("\n")


def load_label_rows(label: str, cdir: Path | None = None) -> np.ndarray:
    """直接讀 labels_* 的 posting list（不需要向量，也不需要 flock）。未知類別丟 KeyError。"""
    cdir = cdir or cache_dir()
    vocab = json.loads((cdir / "labels_vocab.json").read_text(encoding="utf-8"))
    j = vocab.index(label) if label in vocab else -1
    if j < 0:
        raise KeyError(f"unknown label: {label}")
    indptr = np.load(cdir / "labels_indptr.npy")
    rows = np.load(cdir / "labels_rows.npy", mmap_mode="r")
    return np.asarray(rows[indptr[j]:indptr[j + 1]], dtype=np.int64)


def load_rows_file(path: Path) -> np.ndarray:
    """讀 row 清單：.npy 或文字檔（空白／換行分隔的整數）。"""
    path = Path(path)
    if path.suffix == ".npy":
        return np.asarray(np.load(path), dtype=np.int64).ravel()
    return np.asarray(path.read_text(encoding="utf-8").split(), dtype=np.int64)

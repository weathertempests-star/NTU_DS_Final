"""DataStore：把 D 需要的資料整份載入記憶體，依 row 取論文 metadata。

- 向量：`vectors.npy` 用一般 `np.load`（不用 mmap，掛載磁碟上 mmap 會 Bus error，見 wiki/09），
  載入後分塊做 L2 normalize，結果是 float32 (N, 384)。
- 時間與類別：`prepare_data.py` 產生的衍生資料（見 docs/contracts/part-d.md「衍生資料」）。
- 論文內容：依 `line_offsets.npy` 用 `os.pread` 讀 `payloads.jsonl` 的單行；pread 不移動檔案位置，
  多執行緒同時讀也安全（FastAPI 的同步端點跑在 threadpool）。Windows 沒有 pread，改用鎖 + lseek + read。

`get_store()` 是行程內單例，第一次呼叫才載入。
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

NORM_CHUNK = 262_144          # L2 normalize 每塊的列數（約 384 MB float32）


def clean_text(text) -> str:
    """把換行與多餘空白壓成單一空白（標題、摘要、作者都用）。"""
    return " ".join(str(text).split()) if text else ""


def ts_to_date(ts: int) -> str | None:
    """UTC 秒 → ISO 日期 `YYYY-MM-DD`；缺值（< 0）回 None。"""
    if ts is None or ts < 0:
        return None
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d")


def l2_normalize_inplace(X: np.ndarray, chunk: int = NORM_CHUNK) -> np.ndarray:
    """分塊就地 L2 normalize；範數為 0 的列保持全 0（避免除以 0 產生 NaN）。"""
    for a in range(0, len(X), chunk):
        block = X[a:a + chunk]
        norms = np.sqrt(np.einsum("ij,ij->i", block, block, dtype=np.float32))
        norms[norms == 0] = 1.0
        block /= norms[:, None]
    return X


def _importance(rows) -> dict[int, dict]:
    """向 WP5 取重要程度；模組不存在或出錯時回空 dict（延遲 import，避免循環相依）。"""
    try:
        from app.backend.openalex.store import importance
    except Exception:                      # 不只 ImportError：WP5 模組 import 時出錯也不可讓 /papers 變 500
        return {}
    try:
        return importance([int(r) for r in rows]) or {}
    except Exception:
        return {}


_PREAD_LOCK = threading.Lock()


def _pread(fd: int, size: int, offset: int) -> bytes:
    """不移動共享檔案位置的讀取：有 os.pread 就用；Windows 沒有，改用鎖保護 lseek + read。"""
    if hasattr(os, "pread"):
        return os.pread(fd, size, offset)
    with _PREAD_LOCK:
        os.lseek(fd, offset, os.SEEK_SET)
        return os.read(fd, size)


NO_IMPORTANCE = {"cited_by_count": None, "percentile": None, "openalex_percentile": None, "source": "none"}


class DataStore:
    """整份資料在 RAM 的唯讀資料表。row i 對應 vectors.npy 第 i 列。"""

    def __init__(self, data_dir: Path | str | None = None, cache_dir: Path | str | None = None,
                 load_vectors: bool = True):
        from app.backend import config
        self.data_dir = Path(data_dir) if data_dir is not None else Path(config.ARXIV_DATA_DIR)
        self.cache_dir = Path(cache_dir) if cache_dir is not None else Path(config.DATA_CACHE_DIR)
        c = self.cache_dir

        self.v1_ts = np.load(c / "v1_ts.npy")
        self.update_date_ts = np.load(c / "update_date_ts.npy")
        self.first_label = np.load(c / "first_label.npy")
        self.line_offsets = np.load(c / "line_offsets.npy")
        self.n = int(len(self.v1_ts))

        ids = (c / "arxiv_ids.txt").read_bytes().splitlines()[: self.n]   # 容許 Windows 寫出的 CRLF
        self.arxiv_ids = np.array(ids, dtype="S")          # bytes 陣列比 list[str] 省記憶體

        self.labels_vocab: list[str] = json.loads((c / "labels_vocab.json").read_text(encoding="utf-8"))
        self.labels_indptr = np.load(c / "labels_indptr.npy")
        self.labels_rows = np.load(c / "labels_rows.npy")
        self.label_index = {lab: i for i, lab in enumerate(self.labels_vocab)}

        self._payload_path = self.data_dir / "payloads.jsonl"
        # O_BINARY：Windows 預設文字模式會轉換 \r\n、遇 0x1A 視為 EOF；其他平台為 0
        self._payload_fd = os.open(self._payload_path, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        self._payload_size = os.fstat(self._payload_fd).st_size

        self.X: np.ndarray | None = None
        if load_vectors:
            X = np.load(self.data_dir / "vectors.npy")       # 一般讀取，不用 mmap
            if X.dtype != np.float32:
                X = X.astype(np.float32)
            if not X.flags.c_contiguous:
                X = np.ascontiguousarray(X)
            if len(X) != self.n:
                raise ValueError(f"vectors.npy 有 {len(X)} 列，但衍生資料有 {self.n} 列")
            self.X = l2_normalize_inplace(X)

        self._sorted: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        self._sorted_lock = threading.Lock()

    # ---- 類別 ----
    def label_rows(self, label: str) -> np.ndarray:
        """類別的 posting list（int32、遞增）；未知類別回空陣列。"""
        j = self.label_index.get(label)
        if j is None:
            return np.empty(0, dtype=np.int32)
        return self.labels_rows[self.labels_indptr[j]:self.labels_indptr[j + 1]]

    def label_count(self, label: str) -> int:
        j = self.label_index.get(label)
        return 0 if j is None else int(self.labels_indptr[j + 1] - self.labels_indptr[j])

    # ---- 數值欄位的排序索引（filters.py 用）----
    def numeric(self, field: str) -> np.ndarray:
        """數值欄位的原始陣列（int64[N]，缺值 −1）。"""
        if field == "v1_ts":
            return self.v1_ts
        if field == "update_date_ts":
            return self.update_date_ts
        raise ValueError(f"unknown numeric field: {field!r}")

    def sorted_index(self, field: str) -> tuple[np.ndarray, np.ndarray]:
        """回傳 (order, sorted_values)：order 是穩定 argsort，sorted_values = values[order]。第一次用時才建。"""
        with self._sorted_lock:
            if field not in self._sorted:
                values = self.numeric(field)
                order = np.argsort(values, kind="stable")
                self._sorted[field] = (order, values[order])
            return self._sorted[field]

    # ---- 論文 ----
    def arxiv_id(self, row: int) -> str:
        return self.arxiv_ids[row].decode("utf-8")

    def payload(self, row: int) -> dict:
        """讀 payloads.jsonl 第 row 行的原始 dict。"""
        row = int(row)
        if not 0 <= row < self.n:
            raise IndexError(f"row {row} out of range [0, {self.n})")
        start = int(self.line_offsets[row])
        end = int(self.line_offsets[row + 1]) if row + 1 < self.n else self._payload_size
        return json.loads(_pread(self._payload_fd, end - start, start))

    def _paper(self, row: int, abstract: bool) -> dict:
        p = self.payload(row)
        ts = int(self.v1_ts[row])
        out = {
            "row": int(row),
            "arxiv_id": self.arxiv_id(row),
            "title": clean_text(p.get("title")),
            "authors": clean_text(p.get("authors")),
            "labels": list(p.get("labels") or []),
            "v1": ts_to_date(ts),
            "v1_ts": ts,
            "doi": p.get("doi") or None,
        }
        if abstract:
            out["abstract"] = clean_text(p.get("abstract"))
        return out

    def paper(self, row: int, abstract: bool = True) -> dict:
        """單篇論文（Paper 格式，含 importance）。"""
        return self.papers([row], abstract=abstract)[0]

    def papers(self, rows, abstract: bool = True) -> list[dict]:
        """多篇論文，順序與 rows 相同；importance 一次向 WP5 批次查。"""
        rows = [int(r) for r in rows]
        out = [self._paper(r, abstract) for r in rows]
        imp = _importance(rows) if rows else {}
        for d in out:
            d["importance"] = dict(imp.get(d["row"]) or NO_IMPORTANCE)
        return out

    def close(self) -> None:
        if getattr(self, "_payload_fd", None) is not None:
            os.close(self._payload_fd)
            self._payload_fd = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


_STORE: DataStore | None = None
_STORE_LOCK = threading.Lock()


def get_store() -> DataStore:
    """行程內單例；第一次呼叫才載入（全量約 3.1 GiB 向量）。"""
    global _STORE
    if _STORE is None:
        with _STORE_LOCK:
            if _STORE is None:
                _STORE = DataStore()
    return _STORE


def is_loaded() -> bool:
    return _STORE is not None


def set_store(store: DataStore | None) -> None:
    """測試用：替換或清除單例。"""
    global _STORE
    with _STORE_LOCK:
        _STORE = store

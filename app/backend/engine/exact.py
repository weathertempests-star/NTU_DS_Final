"""ExactEngine：filtered exact top-k（cosine，向量已 L2 normalize，所以就是內積）。

兩種計算路徑，結果完全相同，只差速度：
- gather：符合的 rows 在其範圍內很稀疏時，分塊把這些 rows 的向量取出來（fancy index 複製）再乘 query。
- block：符合的 rows 很密（或沒有 filter）時，對 [第一筆, 最後一筆] 的連續區塊直接做矩陣乘
  （切片不複製），再只取符合的位置。
判斷依據是密度 = 符合筆數 / 範圍長度；隨機讀一列的代價約為連續讀的數倍，所以密度 ≥ 0.25 用 block。

Top-k 的同分規則：分數高者在前，同分時 row id 小者在前。
BLAS 的 float32 內積會因列在區塊中的位置不同而差最後 1 ulp（同一向量可能得 1.0 或 0.9999998），
會讓重複向量（同名論文）的同分順序不穩定。所以每塊先用 BLAS 粗算，把「≥ 第 k 名分數 − BAND_EPS」
的候選用 float64 重算（float32 × float32 的乘積在 float64 中是精確的，再四捨五入回 float32，
與位置無關），以重算的分數排序取前 k，再與目前的候選合併；結果與「全部算完再排序」一致。
"""
from __future__ import annotations

import time

import numpy as np

from app.backend.engine.base import SearchResult
from app.backend.engine.filters import eligible_rows

GATHER_CHUNK = 16_384        # gather 每塊列數（約 24 MB 複製）
BLOCK_ROWS = 262_144         # block 每塊列數（切片不複製，只產生分數陣列）
DENSE_RATIO = 0.25           # 密度 ≥ 此值改用 block
BAND_EPS = 3e-5              # 粗算分數的誤差上限（384 維 float32 內積的誤差遠小於此）


def _topk_ordered(scores: np.ndarray, rows: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    """在候選中依（分數降冪、row 升冪）取前 k 筆，回傳已排序結果。"""
    order = np.lexsort((rows, -scores))[:k]
    return rows[order], scores[order]


def _canonical_scores(X: np.ndarray, q64: np.ndarray, rows: np.ndarray) -> np.ndarray:
    """與位置無關的分數：float64 內積後轉回 float32（分塊避免大量複製）。"""
    out = np.empty(len(rows), dtype=np.float32)
    for i in range(0, len(rows), GATHER_CHUNK):
        r = rows[i:i + GATHER_CHUNK]
        out[i:i + len(r)] = X[r].astype(np.float64) @ q64
    return out


def _block_topk(X, q64, scores: np.ndarray, rows: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    """從一塊（rows 遞增、scores 為 BLAS 粗算）中取出前 k 筆，回傳 (rows, 精確分數)，已排序。

    門檻 thr = 粗算的第 k 大分數；粗算 ≥ thr − BAND_EPS 的列一定涵蓋真正的前 k 名，
    只對這些列重算精確分數再排序。
    """
    m = len(scores)
    if m > k:
        thr = np.partition(scores, m - k)[m - k]
        keep = np.flatnonzero(scores >= thr - BAND_EPS)
        rows = rows[keep]
    return _topk_ordered(_canonical_scores(X, q64, rows), rows, k)


class ExactEngine:
    name = "exact"

    def __init__(self, store=None):
        self._store = store

    @property
    def store(self):
        if self._store is None:
            from app.backend.data.store import get_store
            self._store = get_store()
        return self._store

    def search(self, query: np.ndarray, flt: dict | None, k: int) -> SearchResult:
        t0 = time.perf_counter()
        store = self.store
        X = store.X
        q = np.asarray(query, dtype=np.float32).reshape(-1)
        if q.shape[0] != X.shape[1]:
            raise ValueError(f"query dim {q.shape[0]} != {X.shape[1]}")
        if not np.all(np.isfinite(q)):         # NaN／inf（例如空集合的 centroid）會讓所有分數變 NaN、默默回空結果
            raise ValueError("query contains NaN or inf")
        norm = float(np.linalg.norm(q))
        if norm > 0:
            q = q / norm

        elig = eligible_rows(store, flt)
        eligible = store.n if elig is None else int(len(elig))
        k = int(k)
        if k <= 0 or eligible == 0:
            return SearchResult(np.empty(0, np.int64), np.empty(0, np.float32), eligible,
                                (time.perf_counter() - t0) * 1000, self.name)
        if norm == 0:                          # 零向量：全部同分 0，依 row id 取前 k
            top = np.arange(min(k, store.n), dtype=np.int64) if elig is None else elig[:k]
            return SearchResult(top, np.zeros(len(top), np.float32), eligible,
                                (time.perf_counter() - t0) * 1000, self.name)

        best_r = np.empty(0, np.int64)
        best_s = np.empty(0, np.float32)
        q64 = q.astype(np.float64)

        def merge(r: np.ndarray, s: np.ndarray):
            nonlocal best_r, best_s
            r, s = _block_topk(X, q64, s, r, k)
            best_r, best_s = _topk_ordered(np.concatenate([best_s, s]), np.concatenate([best_r, r]), k)

        if elig is None:
            lo, hi, dense = 0, store.n, True
        else:
            lo, hi = int(elig[0]), int(elig[-1]) + 1
            dense = eligible >= DENSE_RATIO * (hi - lo)

        if dense:
            for a in range(lo, hi, BLOCK_ROWS):
                b = min(a + BLOCK_ROWS, hi)
                s = X[a:b] @ q
                if elig is None:
                    merge(np.arange(a, b, dtype=np.int64), s)
                else:
                    i0, i1 = np.searchsorted(elig, [a, b])
                    if i1 > i0:
                        r = elig[i0:i1]
                        merge(r, s[r - a])
        else:
            for i in range(0, eligible, GATHER_CHUNK):
                r = elig[i:i + GATHER_CHUNK]
                merge(r, X[r] @ q)

        return SearchResult(best_r.astype(np.int64, copy=False), best_s.astype(np.float32, copy=False),
                            eligible, (time.perf_counter() - t0) * 1000, self.name)

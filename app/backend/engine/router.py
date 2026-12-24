"""RouterEngine：filtered ANN——pre-filter ＋ 壓縮向量掃描 ＋ 原始向量精排，依符合筆數選路線。

為什麼需要：ExactEngine 的成本是「把符合的列的 float32 向量全部讀一遍」（每列 1.5 KB），
在這台機器上記憶體頻寬約 11 GB/s，全量無 filter 約 230–300 ms、cs.LG（12 萬篇）約 130 ms。
多執行緒分塊也沒有幫助（頻寬已滿），唯一的槓桿是少讀位元組。

方法（selectivity-aware routing）：
1. 先用 app 的 `eligible_rows` 算出符合 filter 的列（真正的 pre-filter，結果一定符合 filter，
   沒有 post-filter 的 recall 損失）。
2. 符合筆數 ≤ max(EXACT_BELOW, 4 × R)：直接精確計算（recall = 1，這時精確本來就快；
   壓縮路線要精排 R 列，符合的列不夠多時省不到時間）。
3. 否則掃描壓縮向量：Z = X · P，P 是 384 維 → DIMS 維的 PCA 主成分（20 萬筆樣本的共變異矩陣特徵分解）。
   掃描量是原本的 DIMS / 384；與 ExactEngine 相同，符合的列夠密就對連續區塊做矩陣乘（切片不複製），
   否則只取符合的列。取壓縮分數前 R = max(RERANK, RERANK_PER_K × k) 名當候選。
4. 候選用原始 float32 向量精排（`exact._block_topk`：BLAS 粗算後只把邊界附近的列用 float64 重算，
   分數與同分規則都和 ExactEngine 相同），取前 k 名。

不需要 faiss：Part C 的 FilterRouter（4-bit PQ fast-scan）需要 AVX2 版的 faiss，pip 在 Windows 上的
faiss-cpu 1.16.1 是 generic 版本，fast-scan 每列約 200 ns，反而比精確計算慢（見 wiki/03-method-c.md）。
PCA 投影只用 numpy／BLAS，每台機器都一樣快。

量測（全量 2,138,591 筆，60 個資料列當查詢，DIMS=96、RERANK=4096）見 wiki/03-method-c.md 的
「app 的 filtered ANN」一節。

索引第一次用到時在背景執行緒建立（全量單獨約 3 秒，伺服器忙時可到 20 秒：特徵分解 ＋ 投影），完成前查詢走精確路線。
`SearchResult.engine` 寫出實際走的路線：`router/exact`、`router/pca96`。
"""
from __future__ import annotations

import threading
import time

import numpy as np

from app.backend.engine.base import SearchResult
from app.backend.engine.exact import (BLOCK_ROWS, DENSE_RATIO, GATHER_CHUNK, ExactEngine, _block_topk,
                                      _topk_ordered)
from app.backend.engine.filters import eligible_rows

DIMS = 96                # 壓縮後的維度（384 → 96：掃描量 1/4）
RERANK = 4096            # 精排候選數下限
RERANK_PER_K = 40        # k 大時候選數 = 40 × k
EXACT_BELOW = 8192       # 符合筆數 ≤ max(此值, EXACT_PER_R × R) 直接精確計算
EXACT_PER_R = 4          # 精排 R 列有固定成本；符合筆數不到 R 的 4 倍時，精確計算反而較快
TRAIN_POINTS = 200_000   # PCA 用的樣本數
SEED = 1234


class RouterEngine:
    name = "router"

    def __init__(self, store=None, background: bool = True, dims: int = DIMS, rerank: int = RERANK,
                 exact_below: int = EXACT_BELOW):
        self._store = store
        self.background = background
        self.dims, self.rerank, self.exact_below = int(dims), int(rerank), int(exact_below)
        self._exact = None
        self.P: np.ndarray | None = None       # (d, dims) float32
        self.Z: np.ndarray | None = None       # (N, dims) float32
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.status = "idle"                   # idle | building | ready | failed
        self.error: str | None = None
        self.build_s: float | None = None
        self.explained: float | None = None    # PCA 保留的變異比例

    @property
    def store(self):
        if self._store is None:
            from app.backend.data.store import get_store
            self._store = get_store()
        return self._store

    @property
    def exact(self) -> ExactEngine:
        if self._exact is None:
            self._exact = ExactEngine(self.store)
        return self._exact

    # ------------------------------------------------------------------ 建索引
    @property
    def ready(self) -> bool:
        return self.status == "ready"

    def ensure_started(self) -> None:
        """第一次查詢時呼叫：背景模式開執行緒建索引，否則同步建好。"""
        if self.status != "idle":
            return
        with self._lock:
            if self.status != "idle":
                return
            self.status = "building"
            if self.background:
                self._thread = threading.Thread(target=self._build_safe, name="router-build", daemon=True)
                self._thread.start()
                return
        self._build_safe()

    def build(self) -> None:
        """同步建好索引（測試、warmup 用）。"""
        if self.status == "idle":
            self.background = False
            self.ensure_started()
        elif self._thread is not None:
            self._thread.join()

    def _build_safe(self) -> None:
        t0 = time.perf_counter()
        try:
            self._build()
            self.status = "ready"
        except Exception as e:                 # noqa: BLE001  建不起來就一直走精確路線
            self.status, self.error = "failed", f"{type(e).__name__}: {e}"
        self.build_s = round(time.perf_counter() - t0, 1)

    def _build(self) -> None:
        X = self.store.X
        n, d = X.shape
        m = min(self.dims, d)
        rng = np.random.default_rng(SEED)
        idx = np.sort(rng.choice(n, min(n, TRAIN_POINTS), replace=False))
        # 共變異矩陣（d × d）的特徵分解；比對樣本做 SVD 快得多（不必算 N × d 的 U）
        C = np.zeros((d, d), dtype=np.float64)
        mu = np.zeros(d, dtype=np.float64)
        for a in range(0, len(idx), 50_000):
            b = X[idx[a:a + 50_000]].astype(np.float64)
            C += b.T @ b
            mu += b.sum(0)
        mu /= len(idx)
        C = C / len(idx) - np.outer(mu, mu)
        w, V = np.linalg.eigh(C)                          # 特徵值遞增
        w, V = w[::-1], V[:, ::-1]
        self.explained = round(float(w[:m].sum() / w.sum()), 4)
        # 不必中心化：q·x 與 q·Px 只差「與 x 無關」的常數項，排序相同
        P = np.ascontiguousarray(V[:, :m], dtype=np.float32)
        Z = np.empty((n, m), dtype=np.float32)
        for a in range(0, n, BLOCK_ROWS):
            np.matmul(X[a:a + BLOCK_ROWS], P, out=Z[a:a + BLOCK_ROWS])
        self.P, self.Z = P, Z

    # ------------------------------------------------------------------ 查詢
    def _result(self, rows, scores, eligible, t0, path) -> SearchResult:
        return SearchResult(np.asarray(rows, np.int64), np.asarray(scores, np.float32), eligible,
                            (time.perf_counter() - t0) * 1000, f"router/{path}")

    def exact_rows(self, q: np.ndarray, q64: np.ndarray, rows: np.ndarray, k: int):
        """在遞增的 rows 中精確取前 k（與 ExactEngine 的 gather 路線相同）。"""
        X = self.store.X
        best_r = np.empty(0, np.int64)
        best_s = np.empty(0, np.float32)
        for i in range(0, len(rows), GATHER_CHUNK):
            r = rows[i:i + GATHER_CHUNK]
            r, sc = _block_topk(X, q64, X[r] @ q, r, k)
            best_r, best_s = _topk_ordered(np.concatenate([best_s, sc]), np.concatenate([best_r, r]), k)
        return best_r, best_s

    def candidates(self, qz: np.ndarray, elig: np.ndarray | None, r: int) -> np.ndarray:
        """壓縮分數前 r 名（遞增 row ids）；elig 為 None 代表全部。"""
        Z = self.Z
        if elig is None:
            s = Z @ qz
            rows = None
        else:
            lo, hi = int(elig[0]), int(elig[-1]) + 1
            if len(elig) >= DENSE_RATIO * (hi - lo):
                s = (Z[lo:hi] @ qz)[elig - lo]
            else:
                s = Z[elig] @ qz
            rows = elig
        if len(s) > r:
            top = np.argpartition(s, len(s) - r)[len(s) - r:]
        else:
            top = np.arange(len(s))
        top = top if rows is None else rows[top]
        return np.sort(top.astype(np.int64, copy=False))

    def search(self, query: np.ndarray, flt: dict | None, k: int) -> SearchResult:
        t0 = time.perf_counter()
        store = self.store
        q = np.asarray(query, dtype=np.float32).reshape(-1)
        if q.shape[0] != store.X.shape[1]:
            raise ValueError(f"query dim {q.shape[0]} != {store.X.shape[1]}")
        if not np.all(np.isfinite(q)):
            raise ValueError("query contains NaN or inf")
        norm = float(np.linalg.norm(q))
        k = int(k)
        self.ensure_started()
        if norm == 0 or k <= 0 or not self.ready:
            res = self.exact.search(q, flt, k)
            why = "exact" if (self.ready or norm == 0 or k <= 0) else f"exact ({self.status})"
            return self._result(res.rows, res.scores, res.eligible, t0, why)
        q = np.ascontiguousarray(q / norm, dtype=np.float32)
        q64 = q.astype(np.float64)

        elig = eligible_rows(store, flt)
        eligible = store.n if elig is None else int(len(elig))
        if eligible == 0:
            return self._result([], [], 0, t0, "exact")
        R = max(self.rerank, RERANK_PER_K * k)
        if eligible <= max(self.exact_below, EXACT_PER_R * R):
            r, s = self.exact_rows(q, q64, elig, k)
            return self._result(r, s, eligible, t0, "exact")

        cand = self.candidates(q @ self.P, elig, R)
        r, s = self.exact_rows(q, q64, cand, k)
        return self._result(r, s, eligible, t0, f"pca{self.P.shape[1]}")

    def search_many(self, queries: np.ndarray, flt: dict | None, k: int) -> list[SearchResult]:
        """同一個 filter 查多個向量，每個查詢的路線與精排方式都和 `search` 相同。

        符合的列只算一次，壓縮向量也只掃一遍（矩陣乘矩陣，各查詢共用同一次記憶體讀取，那是主要成本）。
        `latency_ms` 是整批時間的平均。
        """
        t0 = time.perf_counter()
        Q = np.asarray(queries, dtype=np.float32)
        norms = np.array([np.linalg.norm(q) for q in Q], dtype=np.float32)      # 逐列算，與 search 的捨入相同
        self.ensure_started()
        if len(Q) < 2 or int(k) <= 0 or not self.ready or not np.all(np.isfinite(norms) & (norms > 0)):
            return [self.search(q, flt, k) for q in Q]
        store, k = self.store, int(k)
        Q = np.ascontiguousarray(Q / norms[:, None], dtype=np.float32)
        elig = eligible_rows(store, flt)
        eligible = store.n if elig is None else int(len(elig))
        R = max(self.rerank, RERANK_PER_K * k)
        if eligible <= max(self.exact_below, EXACT_PER_R * R):
            pools, path = [elig] * len(Q), "exact"
        else:
            pools, path = self._candidates_many(Q @ self.P, elig, R), f"pca{self.P.shape[1]}"
        found = [self.exact_rows(q, q.astype(np.float64), rows, k) for q, rows in zip(Q, pools)]
        ms = (time.perf_counter() - t0) * 1000 / len(Q)
        return [SearchResult(r.astype(np.int64, copy=False), s, eligible, ms, f"router/{path}") for r, s in found]

    def _candidates_many(self, qz: np.ndarray, elig: np.ndarray | None, r: int) -> list[np.ndarray]:
        """`candidates` 的多查詢版：qz 是 (m, dims)，回傳每個查詢壓縮分數前 r 名的列（遞增）。"""
        Z = self.Z
        lo, hi = (0, len(Z)) if elig is None else (int(elig[0]), int(elig[-1]) + 1)
        rows = None
        if elig is None or len(elig) >= DENSE_RATIO * (hi - lo):
            S = qz @ Z[lo:hi].T
            if elig is not None and len(elig) < hi - lo:
                out = np.ones(hi - lo, dtype=bool)          # 不符合條件的列給 -inf；符合的筆數遠多於 r，不會被選到
                out[elig - lo] = False
                S[:, np.flatnonzero(out)] = -np.inf
        else:
            S, rows = qz @ Z[elig].T, elig
        tops = [np.argpartition(s, len(s) - r)[len(s) - r:] for s in S]
        return [np.sort(t + lo if rows is None else rows[t]).astype(np.int64, copy=False) for t in tops]

    def info(self) -> dict:
        return {"status": self.status, "error": self.error, "build_s": self.build_s,
                "dims": self.dims, "explained_variance": self.explained, "rerank": self.rerank,
                "exact_below": self.exact_below}

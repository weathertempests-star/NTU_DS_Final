"""分析：精排（取 R 列原始向量算內積）在「剛跑完大型 BLAS」之後的速度。

harness 每個 query 先跑 Exact（大型 sgemv，OpenBLAS 多執行緒），其執行緒結束後還會 spin 一段時間；
此時再呼叫 numpy 的 X[ids] @ q（R x 384 > 9216 個元素時 OpenBLAS 也會開多執行緒）會互搶 CPU。
比較幾種不經 BLAS 的寫法。

用法：.venv/bin/python partc/bench_rerank_blas.py Dataset/arxiv_small
"""
import sys
import time
from pathlib import Path

import faiss
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Term_Project_Part_II_filtered_bench import load_vectors  # noqa: E402


def main():
    X = load_vectors(sys.argv[1] if len(sys.argv) > 1 else "Dataset/arxiv_small", "cosine")
    n, d = X.shape
    rng = np.random.default_rng(0)
    qs = X[rng.integers(0, n, 100)].copy()
    big = X[: n // 4]

    def matmul(q, ids):
        return X[ids] @ q

    def einsum(q, ids):
        return np.einsum("ij,j->i", X[ids], q)

    def mulsum(q, ids):
        return (X[ids] * q).sum(1)

    def chunked(q, ids):
        return np.concatenate([X[ids[i:i + 16]] @ q for i in range(0, len(ids), 16)])

    def faiss_ny(q, ids):
        g = X[ids]
        out = np.empty(len(ids), dtype=np.float32)
        faiss.fvec_inner_products_ny(faiss.swig_ptr(out), faiss.swig_ptr(q), faiss.swig_ptr(g), d, len(ids))
        return out

    for R in (256, 512, 1024):
        idss = [np.sort(rng.choice(n, R, replace=False)) for _ in qs]
        ref = [X[i] @ q for q, i in zip(qs, idss)]
        for name, f in (("matmul", matmul), ("einsum", einsum), ("mulsum", mulsum),
                        ("chunked16", chunked), ("faiss_ny", faiss_ny)):
            for interfere in (False, True):
                ts = []
                for q, ids, r in zip(qs, idss, ref):
                    if interfere:
                        big @ q                  # 模擬 Exact 的大型 sgemv
                    t = time.perf_counter()
                    s = f(q, ids)
                    ts.append(time.perf_counter() - t)
                    assert np.allclose(s, r, atol=1e-5)
                print(f"R={R:5d} {name:10s} {'after-BLAS' if interfere else 'quiet     '} "
                      f"mean {np.mean(ts) * 1000:.3f} ms  p95 {np.percentile(ts, 95) * 1000:.3f}", flush=True)


if __name__ == "__main__":
    main()

"""分析：單執行緒下，各種壓縮碼掃描「連續 n 筆」並取前 R 名的速度（ns／列）。

用法：.venv/bin/python partc/bench_codec_speed.py Dataset/arxiv_small
"""
import sys
import time
from pathlib import Path

import faiss
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Term_Project_Part_II_filtered_bench import load_vectors  # noqa: E402


def build(X, kind, m, chunk=4096):
    n, d = X.shape
    nlist = (n + chunk - 1) // chunk
    quant = faiss.IndexFlatIP(d)
    quant.add(np.zeros((nlist, d), dtype=np.float32))
    if kind == "sq8":
        idx = faiss.IndexIVFScalarQuantizer(quant, d, nlist, faiss.ScalarQuantizer.QT_8bit,
                                            faiss.METRIC_INNER_PRODUCT, False)
    else:
        idx = faiss.IndexIVFPQ(quant, d, nlist, m, 4, faiss.METRIC_INNER_PRODUCT)
        idx.by_residual = False
    idx.train(X[:100_000])
    ids = np.arange(n, dtype=np.int64)
    lists = ids // chunk
    idx.add_core(n, faiss.swig_ptr(X), faiss.swig_ptr(ids), faiss.swig_ptr(lists))
    if kind != "sq8":
        idx = faiss.IndexIVFPQFastScan(idx)
    idx.parallel_mode = 0
    return idx, quant, nlist


def main():
    faiss.omp_set_num_threads(1)
    X = load_vectors(sys.argv[1] if len(sys.argv) > 1 else "Dataset/arxiv_small", "cosine")
    rng = np.random.default_rng(0)
    qs = X[rng.integers(0, len(X), 30)].copy()
    for kind, m in (("pq", 64), ("pq", 96), ("pq", 128), ("pq", 192), ("sq8", 0)):
        idx, quant, nlist = build(X, kind, m)
        for R in (128, 256, 512, 1024):
            D = np.empty(R, dtype=np.float32)
            I = np.empty(R, dtype=np.int64)
            lists = np.arange(nlist, dtype=np.int64)
            cd = np.zeros(nlist, dtype=np.float32)
            p = faiss.SearchParametersIVF(nprobe=nlist)
            best = 1e9
            for _ in range(3):
                t = time.perf_counter()
                for q in qs:
                    idx.search_preassigned_c(1, faiss.swig_ptr(q), R, faiss.swig_ptr(lists), faiss.swig_ptr(cd),
                                             faiss.swig_ptr(D), faiss.swig_ptr(I), False, p)
                best = min(best, (time.perf_counter() - t) / len(qs))
            print(f"{kind}{m:<4d} R={R:5d}: {best * 1000:7.3f} ms per {len(X):,} rows = {best * 1e9 / len(X):5.1f} ns/row",
                  flush=True)


if __name__ == "__main__":
    main()

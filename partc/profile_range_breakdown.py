"""分析：range 查詢時間拆解（filter 計畫、壓縮碼掃描、精排）。

用法：.venv/bin/python partc/profile_range_breakdown.py Dataset/arxiv_small --queries 1000 [--pq-m 128 --rerank 512]
"""
import argparse
import importlib.util
import sys
import time
from pathlib import Path

import faiss
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Term_Project_Part_II_filtered_bench import Context, PayloadIndex, load_tests, load_vectors, prepare_query  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--queries", type=int, default=1000)
    ap.add_argument("--pq-m", type=int, default=128)
    ap.add_argument("--rerank", type=int, default=512)
    args = ap.parse_args()
    faiss.omp_set_num_threads(1)
    spec = importlib.util.spec_from_file_location("plug_b", ROOT / "Term_Project_Part_II_my_method.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    payload = PayloadIndex.load(args.dataset)
    tests = load_tests(args.dataset, args.queries)
    X = load_vectors(args.dataset, "cosine")
    ctx = Context(args.dataset, X, payload, "cosine")
    R = mod.FilterRouter(pq_m=args.pq_m, rerank=args.rerank)
    R.build(ctx)
    tp, ts, tr, cnt = [], [], [], []
    for t in tests:
        c = t["conditions"]
        q = prepare_query(t["query"], "cosine")
        t0 = time.perf_counter()
        p = R.plan(c)
        t1 = time.perf_counter()
        if p is None or p[0] != "range" or p[3] - p[2] <= R.exact_below:
            continue
        info = R.ranges[p[1]]
        lo, hi = p[2], p[3]
        ch = R.chunk
        sel = faiss.IDSelectorRange(lo, hi, True)
        pos = R._scan(info["index"], lo // ch, (hi - 1) // ch + 1, q, 10, sel)
        t2 = time.perf_counter()
        R._exact_rows(info["perm"][pos], q, 10)
        t3 = time.perf_counter()
        tp.append(t1 - t0); ts.append(t2 - t1); tr.append(t3 - t2); cnt.append(hi - lo)
    f = lambda v: f"{np.mean(v) * 1000:.3f}"
    print(f"{len(cnt)} range queries, eligible mean {np.mean(cnt):.0f}: plan {f(tp)} ms, scan {f(ts)} ms, rerank {f(tr)} ms")
    print(f"scan ns/row = {np.sum(ts) / np.sum(cnt) * 1e9:.2f}")


if __name__ == "__main__":
    main()

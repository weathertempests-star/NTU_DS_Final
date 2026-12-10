"""分析：在 harness 的 Context 上單獨量測 FilterRouter 各路線的時間（可選擇是否交錯跑 Exact）。

用來找出執行緒互搶（OpenBLAS 與 faiss OpenMP）之類的問題，不是交件程式的一部分。
用法：.venv/bin/python partc/profile_paths.py Dataset/arxiv_small --queries 600 [--interleave-exact]
"""
import argparse
import importlib.util
import sys
import time
from collections import defaultdict
from pathlib import Path

import faiss
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Term_Project_Part_II_filtered_bench import (Context, Exact, PayloadIndex, load_tests,  # noqa: E402
                                                 load_vectors, prepare_query)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--queries", type=int, default=600)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--plugin", default=str(ROOT / "Term_Project_Part_II_my_method.py"))
    ap.add_argument("--variant", default=None, help="partc/variants.py 中的名稱前綴；預設用 plugin 的 METHODS[0]")
    ap.add_argument("--interleave-exact", action="store_true")
    args = ap.parse_args()
    faiss.omp_set_num_threads(args.threads)

    spec = importlib.util.spec_from_file_location("plug", args.plugin)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    methods = mod.METHODS
    if args.variant:
        methods = [m for m in methods if m.name.startswith(args.variant)]
    payload = PayloadIndex.load(args.dataset)
    tests = load_tests(args.dataset, args.queries)
    X = load_vectors(args.dataset, "cosine")
    ctx = Context(args.dataset, X, payload, "cosine")
    ex = Exact()
    ex.build(ctx)
    for m in methods:
        m.build(ctx)
        prep = [(prepare_query(t["query"], "cosine"), t["conditions"]) for t in tests]
        times = defaultdict(list)
        for q, c in prep[:5]:
            m.search(q, c, 10)
        for q, c in prep:
            if args.interleave_exact:
                ex.search(q, c, 10)
            p = m.plan(c)
            key = "fallback" if p is None else p[0]
            t = time.perf_counter()
            m.search(q, c, 10)
            times[key].append((time.perf_counter() - t) * 1000)
        allt = np.concatenate([np.array(v) for v in times.values()])
        print(f"{m.name}: mean {allt.mean():.3f} ms")
        for key, v in sorted(times.items()):
            v = np.array(v)
            print(f"  {key:9s} n={len(v):4d} mean={v.mean():.3f} p50={np.median(v):.3f} p95={np.percentile(v, 95):.3f}")


if __name__ == "__main__":
    main()

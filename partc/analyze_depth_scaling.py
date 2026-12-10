"""分析：PQ fast-scan 粗排需要的 rerank 深度如何隨「符合筆數」成長（推估全量資料要多大的 R）。

用 tests 的 query 向量，在時間排序後的前 n 筆（n = 25k、50k、100k、200k）上找精確 top-10，
記錄它們在 fast-scan 粗排中的最大名次。

用法：.venv/bin/python partc/analyze_depth_scaling.py Dataset/arxiv_small --queries 300 --pq-m 128
"""
import argparse
import importlib.util
import sys
from pathlib import Path

import faiss
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from Term_Project_Part_II_filtered_bench import Context, PayloadIndex, load_tests, load_vectors, prepare_query  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--queries", type=int, default=300)
    ap.add_argument("--pq-m", type=int, default=128)
    ap.add_argument("--sizes", default="25000,50000,100000,200000")
    args = ap.parse_args()
    faiss.omp_set_num_threads(1)
    spec = importlib.util.spec_from_file_location("plug_s", ROOT / "Term_Project_Part_II_my_method.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    payload = PayloadIndex.load(args.dataset)
    tests = load_tests(args.dataset, args.queries)
    X = load_vectors(args.dataset, "cosine")
    ctx = Context(args.dataset, X, payload, "cosine")
    depth_cap = 8192
    R = mod.FilterRouter(pq_m=args.pq_m, rerank=depth_cap, ivf_fields=())
    R.build(ctx)
    info = next(iter(R.ranges.values()))
    qs = [prepare_query(t["query"], "cosine") for t in tests]
    for n in [int(s) for s in args.sizes.split(",")]:
        n = min(n, info["m"])
        rows = info["perm"][:n]
        ds = []
        for q in qs:
            s = X[rows] @ q
            top = rows[np.argsort(-s)[:10]]
            sel = faiss.IDSelectorRange(0, n, True) if n % R.chunk else None
            cand = info["perm"][R._scan(info["index"], 0, (n - 1) // R.chunk + 1, q, 10, sel)]
            pos = {int(r): i for i, r in enumerate(cand.tolist())}
            ds.append(max(pos.get(int(r), depth_cap) for r in top))
        ds = np.array(ds)
        print(f"n={n:7d}  depth p50 {np.percentile(ds, 50):6.0f}  p90 {np.percentile(ds, 90):6.0f}  "
              f"p99 {np.percentile(ds, 99):6.0f}  max {ds.max():6.0f}  "
              + "  ".join(f"R{r}:{np.mean(ds < r):.3f}" for r in (256, 512, 1024, 2048, 4096)), flush=True)


if __name__ == "__main__":
    main()

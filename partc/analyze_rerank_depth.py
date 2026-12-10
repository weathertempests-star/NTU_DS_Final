"""分析：壓縮碼粗排時，精確 top-10 最深落在第幾名（決定 rerank 要取多少候選）。

對 labels 與 update_date_ts 兩類 test，用 FilterRouter 建好的倒排表掃描「全部」符合列，
取前 depth 名，找出精確 top-10 在粗排中的最大名次。輸出名次分位數與「R 取多少時 recall=1」的比例。

用法：.venv/bin/python partc/analyze_rerank_depth.py Dataset/arxiv_small --queries 2000 --codec pq --pq-m 96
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
    ap.add_argument("--queries", type=int, default=2000)
    ap.add_argument("--codec", default="pq")
    ap.add_argument("--pq-m", type=int, default=96)
    ap.add_argument("--depth", type=int, default=4096)
    args = ap.parse_args()
    faiss.omp_set_num_threads(1)
    spec = importlib.util.spec_from_file_location("plug_d", ROOT / "Term_Project_Part_II_my_method.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    payload = PayloadIndex.load(args.dataset)
    tests = load_tests(args.dataset, args.queries)
    X = load_vectors(args.dataset, "cosine")
    ctx = Context(args.dataset, X, payload, "cosine")
    R = mod.FilterRouter(codec=args.codec, pq_m=args.pq_m, rerank=args.depth)
    R.build(ctx)
    k = 10
    out = {"kw": [], "range": []}
    for t in tests:
        p = R.plan(t["conditions"])
        if p is None or p[0] == "rows":
            continue
        q = prepare_query(t["query"], "cosine")
        if p[0] == "kw":
            rows = np.asarray(payload.inverted[p[1]][p[2]], dtype=np.int64)
            li = R.kw_lists[p[1]][p[2]]
            cand = R._scan(R.kw_index[p[1]], li, li + 1, q, k)
        else:
            info = R.ranges[p[1]]
            rows = info["perm"][p[2]:p[3]]
            ch = R.chunk
            sel = faiss.IDSelectorRange(p[2], p[3], True)
            cand = info["perm"][R._scan(info["index"], p[2] // ch, (p[3] - 1) // ch + 1, q, k, sel)]
        if len(rows) <= args.depth:
            continue
        s = X[rows] @ q
        top = rows[np.argsort(-s)[:k]]
        kth = np.sort(s)[-k]
        pos = {int(r): i for i, r in enumerate(cand.tolist())}
        depth = max(pos.get(int(r), args.depth) for r in top)
        out[p[0]].append((depth, len(rows), float(kth)))
    for kind, v in out.items():
        if not v:
            continue
        a = np.array(v)
        print(f"{kind}: n={len(a)} eligible median {np.median(a[:, 1]):.0f}; "
              f"depth p50/p90/p99/max = {np.percentile(a[:, 0], 50):.0f}/{np.percentile(a[:, 0], 90):.0f}/"
              f"{np.percentile(a[:, 0], 99):.0f}/{a[:, 0].max():.0f}")
        for Rr in (64, 128, 256, 512, 1024, 2048):
            print(f"   R={Rr:5d}: all-10-found {np.mean(a[:, 0] < Rr):.4f}")
        worst = a[np.argsort(-a[:, 0])[:5]]
        print("   worst (depth, eligible, 10th score):", [tuple(np.round(w, 3)) for w in worst])


if __name__ == "__main__":
    main()

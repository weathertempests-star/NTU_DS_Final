"""分析：update_date_ts range 查詢在不同搜尋路線／參數下的 recall 與時間（不經 harness）。

路線：
  ivf     分群 SQ8 倒排表 + IDSelectorRange(assume_sorted)，掃 nprobe 群，再精排
  hnsw    共用 HNSW + IDSelectorTranslated(row -> 時間位置)，efSearch = ef
  post    共用 HNSW 不帶 filter 取 ef 個候選，再檢查時間（post-filter）
  union   hnsw 與 ivf 的候選合併後精排
recall 以「perm[lo:hi] 上的精確 top-10」為準。只用 range 類 test。
另外可用 --labels 分析 labels 的「類別 x 群」探測數。

用法：.venv/bin/python partc/analyze_range_paths.py Dataset/arxiv_small --queries 1500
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


def load_cls(path):
    spec = importlib.util.spec_from_file_location("plug_an", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.FilterRouter


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--queries", type=int, default=1500)
    ap.add_argument("--nlist", type=int, default=1024)
    ap.add_argument("--probes", default="16,32,64,128,256")
    ap.add_argument("--efs", default="32,64,128,256,512")
    ap.add_argument("--labels", action="store_true", help="改為分析 labels 的群探測")
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()
    faiss.omp_set_num_threads(args.threads)

    payload = PayloadIndex.load(args.dataset)
    tests = load_tests(args.dataset, args.queries)
    X = load_vectors(args.dataset, "cosine")
    ctx = Context(args.dataset, X, payload, "cosine")
    R = load_cls(ROOT / "Term_Project_Part_II_my_method.py")(nlist=args.nlist, range_hnsw_above=0,
                                                              label_full_below=0)
    R.build(ctx)
    k = 10
    work = []
    for t in tests:
        p = R.plan(t["conditions"])
        if p is None:
            continue
        q = prepare_query(t["query"], "cosine")
        if not args.labels and p[0] == "range" and p[3] - p[2] > 1000:
            rows = R.ranges[p[1]]["perm"][p[2]:p[3]]
        elif args.labels and p[0] == "kw":
            rows = np.asarray(payload.inverted[p[1]][p[2]], dtype=np.int64)
        else:
            continue
        s = X[rows] @ q
        truth = set(rows[np.argsort(-s)[:k]].tolist())
        work.append((q, p, truth, len(rows)))
    print(f"{len(work)} queries; eligible median {np.median([w[3] for w in work]):.0f}")

    def run(label, fn):
        rec, ms, = [], []
        for q, p, truth, cnt in work:
            t = time.perf_counter()
            ids = fn(q, p)
            ms.append((time.perf_counter() - t) * 1000)
            rec.append(len(truth & set(ids)) / k)
        rec = np.array(rec)
        print(f"  {label:28s} recall {rec.mean():.4f}  (<1: {np.mean(rec < 1):.3f})  mean {np.mean(ms):.3f} ms  p95 {np.percentile(ms, 95):.3f}")

    if args.labels:
        for npb in [int(x) for x in args.probes.split(",")]:
            def f(q, p, npb=npb):
                base, nonempty = R.kw_lists[p[1]][p[2]]
                I, D = R._nearest_lists(q, npb)
                cand = R._scan(R.kw_index[p[1]], base + I, D, q, k)
                return R._exact_rows(cand, q, k)
            run(f"label ivf nprobe={npb}", f)
        run("label full scan", lambda q, p: R._search_kw(p[1], p[2], 0, q, k))
        return

    def ivf(q, p, npb):
        info = R.ranges[p[1]]
        sel = faiss.IDSelectorRange(p[2], p[3], True)
        I, D = R._nearest_lists(q, npb)
        pos = R._scan(info["index"], I, D, q, k, sel)
        return R._exact_rows(info["perm"][pos], q, k)

    def hnsw(q, p, ef):
        info = R.ranges[p[1]]
        sel = faiss.IDSelectorTranslated(info["idmap"], faiss.IDSelectorRange(p[2], p[3]))
        _, I = R.hnsw.search(q.reshape(1, -1), k, params=faiss.SearchParametersHNSW(efSearch=ef, sel=sel))
        return I[0][I[0] >= 0].tolist()

    vals = payload.numeric[next(iter(R.ranges))]

    def post(q, p, ef):
        info = R.ranges[p[1]]
        lo_v, hi_v = info["vals"][p[2]], info["vals"][p[3] - 1]
        _, I = R.hnsw.search(q.reshape(1, -1), ef, params=faiss.SearchParametersHNSW(efSearch=ef))
        I = I[0][I[0] >= 0]
        v = vals[I]
        return I[(v >= lo_v) & (v <= hi_v)][:k].tolist()

    for npb in [int(x) for x in args.probes.split(",")]:
        run(f"ivf nprobe={npb}", lambda q, p, npb=npb: ivf(q, p, npb))
    run("ivf all lists", lambda q, p: ivf(q, p, R.nl))
    for ef in [int(x) for x in args.efs.split(",")]:
        run(f"hnsw-sel ef={ef}", lambda q, p, ef=ef: hnsw(q, p, ef))
    for ef in [int(x) for x in args.efs.split(",")]:
        run(f"hnsw-post ef={ef}", lambda q, p, ef=ef: post(q, p, ef))
    for ef, npb in [(64, 16), (64, 32), (128, 32), (128, 64)]:
        def u(q, p, ef=ef, npb=npb):
            info = R.ranges[p[1]]
            a = np.asarray(hnsw(q, p, ef), dtype=np.int64)
            sel = faiss.IDSelectorRange(p[2], p[3], True)
            I, D = R._nearest_lists(q, npb)
            pos = R._scan(info["index"], I, D, q, k, sel)
            return R._exact_rows(np.unique(np.concatenate([a, info["perm"][pos]])), q, k)
        run(f"union hnsw{ef}+ivf{npb}", u)


if __name__ == "__main__":
    main()

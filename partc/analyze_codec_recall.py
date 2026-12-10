"""分析：壓縮碼（PCA 降維 + SQ8）先粗排、再用原始向量精排時，需要多少候選 R 才能保住 recall@10。

在 arxiv_small 上用真實 tests 的 filter（labels、submitter、update_date_ts 範圍）求出 eligible rows，
比較「粗排前 R 名」是否包含精確 top-10。只用來挑參數，不是交件程式的一部分。

用法：.venv/bin/python partc/analyze_codec_recall.py Dataset/arxiv_small --queries 600
"""
import argparse
import sys
import time
from pathlib import Path

import faiss
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from Term_Project_Part_II_filtered_bench import PayloadIndex, load_tests, load_vectors, prepare_query  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--queries", type=int, default=600)
    ap.add_argument("--dims", default="64,96,128,192,384")
    ap.add_argument("--R", default="10,20,40,80,160,320")
    args = ap.parse_args()

    payload = PayloadIndex.load(args.dataset)
    tests = load_tests(args.dataset, args.queries)
    X = load_vectors(args.dataset, "cosine")
    n, d = X.shape
    k = 10
    Rs = [int(r) for r in args.R.split(",")]
    rng = np.random.default_rng(0)
    sample = X[rng.choice(n, min(n, 100_000), replace=False)]

    # 預先算好每個 test 的 eligible 與精確 top-k（只保留 eligible > k 的 test，否則粗排沒意義）
    work = []
    for t in tests:
        elig = payload.eligible(t["conditions"])
        if len(elig) <= k:
            continue
        q = prepare_query(t["query"], "cosine")
        s = X[elig] @ q
        top = elig[np.argsort(-s, kind="stable")[:k]]
        kind = next(iter(t["conditions"]["and"][0]))
        work.append((q, elig, set(top.tolist()), kind))
    print(f"{len(work)} tests with > k eligible rows")

    for dr in [int(x) for x in args.dims.split(",")]:
        t0 = time.perf_counter()
        if dr < d:
            pca = faiss.PCAMatrix(d, dr)
            pca.train(sample)
            Y = pca.apply(X)
        else:
            pca, Y = None, X
        sq = faiss.ScalarQuantizer(dr, faiss.ScalarQuantizer.QT_8bit)
        sq.train(Y[: min(n, 200_000)])
        Yd = sq.decode(sq.compute_codes(Y))
        print(f"\n== PCA {dr} + SQ8 (prep {time.perf_counter() - t0:.1f}s) ==")
        hit = {kind: np.zeros(len(Rs)) for kind in ("labels", "submitter", "update_date_ts")}
        cnt = {kind: 0 for kind in hit}
        for q, elig, truth, kind in work:
            qq = pca.apply(q.reshape(1, -1))[0] if pca is not None else q
            s = Yd[elig] @ qq
            order = elig[np.argsort(-s)]
            for j, R in enumerate(Rs):
                hit[kind][j] += len(truth & set(order[:R].tolist())) / k
            cnt[kind] += 1
        for kind in hit:
            if cnt[kind]:
                print(f"  {kind:15s} n={cnt[kind]:4d} " + "  ".join(
                    f"R={R}:{hit[kind][j] / cnt[kind]:.4f}" for j, R in enumerate(Rs)))


if __name__ == "__main__":
    main()

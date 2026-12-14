"""RouterEngine（filtered ANN）vs ExactEngine：recall@k 與延遲。

用法（repo 根目錄）：
    python -m app.backend.scripts.bench_router                     # 全量，每種 filter 60 個查詢
    python -m app.backend.scripts.bench_router --data Dataset/arxiv_small --cache app/data_cache_small

查詢 = 隨機抽的資料列向量（與 Part C 的 harness 相同做法）。兩個引擎輪流跑同一個查詢，
recall = |router ∩ exact| / |exact|。結果印成 markdown 表格。
"""
from __future__ import annotations

import argparse
import sys
import time

import numpy as np

from app.backend.data.store import DataStore
from app.backend.engine.exact import ExactEngine
from app.backend.engine.router import RouterEngine
from app.backend.services.timeline import year_bounds


def filters(store) -> dict[str, dict | None]:
    y15, _ = year_bounds(2015)
    _, y17 = year_bounds(2017)
    big = max(store.labels_vocab, key=store.label_count)
    return {
        "無 filter": None,
        f"類別 {big}": {"labels": {"match": {"value": big}}},
        "類別 cs.CL": {"labels": {"match": {"value": "cs.CL"}}},
        "時間 ≥ 2015": {"v1_ts": {"range": {"gte": y15}}},
        "cs.LG ∧ 2015–2017": {"and": [{"labels": {"match": {"value": "cs.LG"}}},
                                       {"v1_ts": {"range": {"gte": y15, "lt": y17}}}]},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default=None)
    ap.add_argument("--cache", default=None)
    ap.add_argument("--queries", type=int, default=60)
    ap.add_argument("--k", type=int, nargs="+", default=[10, 100])
    args = ap.parse_args(argv)

    store = DataStore(data_dir=args.data, cache_dir=args.cache)
    ex, rt = ExactEngine(store), RouterEngine(store, background=False)
    t0 = time.perf_counter()
    rt.build()
    print(f"router build {time.perf_counter() - t0:.1f}s  {rt.info()}\n", flush=True)
    rng = np.random.default_rng(7)
    qs = rng.integers(0, store.n, args.queries)
    print("| filter | 符合筆數 | k | 路線 | recall@k | router 中位數 ms | exact 中位數 ms | 加速 |")
    print("|---|---:|---:|---|---:|---:|---:|---:|")
    for name, flt in filters(store).items():
        for k in args.k:
            rec, lr, le = [], [], []
            path = eligible = None
            for i in qs:
                q = store.X[i]
                b = ex.search(q, flt, k)
                a = rt.search(q, flt, k)
                le.append(b.latency_ms)
                lr.append(a.latency_ms)
                rec.append(len(set(a.rows.tolist()) & set(b.rows.tolist())) / max(1, len(b.rows)))
                path, eligible = a.engine, a.eligible
            mr, me = float(np.median(lr)), float(np.median(le))
            print(f"| {name} | {eligible:,} | {k} | {path} | {np.mean(rec):.4f} | {mr:.1f} | {me:.1f} | "
                  f"{me / mr:.1f}× |", flush=True)
    store.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""推薦論文的評估（E8）：條件有沒有違反、收藏跨主題時各主題是否都有結果、查詢時間；最後比較整批與逐一查詢。

用法（repo 根目錄；不連網、不呼叫 LLM）：
    python -m app.backend.scripts.eval_recommend                          # 全量，100 組收藏，約 6 分鐘
    python -m app.backend.scripts.eval_recommend --groups 0               # 只比較整批與逐一查詢，約 1 分鐘
    python -m app.backend.scripts.eval_recommend --groups 10 --data Dataset/arxiv_small --cache app/data_cache_small

- 模擬收藏：每組 6 篇，來自兩個主題。主題 = 從一個類別隨機抽一篇，取它在同類別裡最相似的幾篇。
  兩個主題的類別不同；篇數分成平均（3＋3）與偏重（5＋1）兩種。
- 比較兩種做法，filter、引擎、k 都相同：
    rrf       每篇收藏各查一次，再合併名次（services/recommend.py 目前的做法）
    centroid  6 篇的向量平均成一個，只查一次
- 每篇結果歸到「最接近的收藏」所屬的主題。少數主題的比例：前 20 名中屬於篇數較少那個主題的比例（3＋3 時取較少的一邊）。
"""
from __future__ import annotations

import argparse
import platform
import sys
import time

import numpy as np

from app.backend.data.store import DataStore, clean_text, set_store
from app.backend.engine.router import RouterEngine
from app.backend.services.recommend import MARGIN, recommend
from app.backend.services.search import build_filter
from app.backend.services.vertical import normalize_title

MIN_LABEL = 2000        # 類別至少幾篇才拿來抽主題


def neighbors(store, engine, row: int, label: str, n: int) -> list[int]:
    """row 與同類別裡最相似的 n-1 篇，標題不重複。"""
    out, seen = [row], {normalize_title(clean_text(store.payload(row).get("title")))}
    for r in engine.search(store.X[row], {"labels": {"match": {"value": label}}}, n + 20).rows.tolist():
        t = normalize_title(clean_text(store.payload(r).get("title")))
        if r != row and t not in seen and len(out) < n:
            out.append(int(r))
            seen.add(t)
    return out


def centroid(store, engine, seeds: list[int], k: int) -> tuple[list[int], float]:
    t = time.perf_counter()
    q = np.asarray(store.X[seeds], dtype=np.float32).mean(axis=0)
    q /= np.linalg.norm(q)
    flt = {"and": [{"not": {"rows": {"match": {"any": sorted(seeds)}}}}]}
    seen = {normalize_title(clean_text(store.payload(s).get("title"))) for s in seeds}
    keep = []
    for r in engine.search(q, flt, k + MARGIN).rows.tolist():
        t2 = normalize_title(clean_text(store.payload(r).get("title")))
        if len(keep) < k and t2 not in seen:
            seen.add(t2)
            keep.append(r)
    return keep, (time.perf_counter() - t) * 1000


def speed(store, engine, rng, label: str, repeat: int = 20) -> None:
    """同一個 filter 查多篇：逐一呼叫 `search` 與整批 `search_many` 的時間，並確認結果相同。"""
    print("\n整批與逐一查詢（p50，各 20 次，k=30）\n\n| 條件 | 符合筆數 | 收藏篇數 | 逐一 ms | 整批 ms | 倍數 | 結果相同 |")
    print("|---|---:|---:|---:|---:|---:|---|")
    ways = {"one": lambda Q, flt: [engine.search(q, flt, 30) for q in Q], "many": lambda Q, flt: engine.search_many(Q, flt, 30)}
    for name, category, year in (("全 arXiv", None, None), (f"類別 {label}", label, None), ("2020 年以後", None, 2020)):
        pool = store.label_rows(category) if category else np.arange(store.n)
        for n in (1, 6, 12):
            ms, same = {"one": [], "many": []}, True
            for i in range(repeat + 2):
                seeds = sorted(int(x) for x in rng.choice(pool, n, replace=False))
                base = build_filter(category, year, None)
                flt = {"and": [*(base["and"] if base else []), {"not": {"rows": {"match": {"any": seeds}}}}]}
                got = {}
                for how in (("one", "many"), ("many", "one"))[i % 2]:       # 輪流先跑，抵銷快取的影響
                    t = time.perf_counter()
                    got[how] = ways[how](store.X[seeds], flt)
                    if i >= 2:                                              # 前兩次暖機
                        ms[how].append((time.perf_counter() - t) * 1000)
                same &= all(np.array_equal(a.rows, b.rows) for a, b in zip(got["one"], got["many"]))
            one, many = (float(np.percentile(ms[x], 50)) for x in ("one", "many"))
            print(f"| {name} | {got['one'][0].eligible:,} | {n} | {one:.0f} | {many:.0f} | {one / many:.1f}× | {'是' if same else '否'} |", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default=None)
    ap.add_argument("--cache", default=None)
    ap.add_argument("--groups", type=int, default=100)
    ap.add_argument("--k", type=int, default=20)
    ap.add_argument("--rng", type=int, default=20261224)
    args = ap.parse_args(argv)

    store = DataStore(data_dir=args.data, cache_dir=args.cache)
    set_store(store)
    engine = RouterEngine(store, background=False)
    engine.build()
    rng = np.random.default_rng(args.rng)
    labels = [x for x in store.label_index if store.label_count(x) >= MIN_LABEL]
    print(f"資料 {store.n:,} 篇；{platform.platform()}；k={args.k}；{args.groups} 組；{len(labels)} 個類別；亂數種子 {args.rng}")
    recommend([int(store.label_rows(labels[0])[0])], store=store, engine=engine)      # 暖機

    rows, bad, checked = [], 0, 0
    for g in range(args.groups):
        pair = [str(x) for x in rng.choice(labels, 2, replace=False)]
        topics = [neighbors(store, engine, int(rng.choice(store.label_rows(x))), x, 5) for x in pair]
        for name, sizes in (("3＋3", (3, 3)), ("5＋1", (5, 1))):
            parts = [t[:n] for t, n in zip(topics, sizes)]
            seeds = parts[0] + parts[1]
            if len(set(seeds)) < 6:                 # 兩個主題剛好撞到同一篇，或同類別湊不滿
                continue
            sim_of = store.X[seeds] / np.linalg.norm(store.X[seeds], axis=1, keepdims=True)
            t = time.perf_counter()
            res = recommend(seeds, k=args.k, store=store, engine=engine)
            ms = {"rrf": (time.perf_counter() - t) * 1000}
            got = {"rrf": [p["row"] for p in res["results"]]}
            got["centroid"], ms["centroid"] = centroid(store, engine, seeds, args.k)
            for how, r in got.items():
                checked += len(r)
                bad += len(set(r) & set(seeds)) + (len(r) - len(set(r)))
                sims = store.X[r] @ sim_of.T        # 結果 × 收藏
                near = sims.argmax(axis=1)
                n1 = int((near >= sizes[0]).sum())  # 屬於第二個主題
                minor = min(n1, len(r) - n1) if sizes[0] == sizes[1] else n1
                rows.append({"split": name, "how": how, "minor": minor / len(r), "covered": len(set(near.tolist())),
                             "sim": float(sims.max(axis=1).mean()), "ms": ms[how]})
        if (g + 1) % 20 == 0:
            print(f"  {g + 1}/{args.groups} 組", flush=True)

    # filter 條件：隨機加上類別與年份，用原始資料重新檢查
    for _ in range(args.groups):
        label = str(rng.choice(labels))
        seeds = [int(x) for x in rng.choice(store.label_rows(label), 3, replace=False)]
        y0 = int(rng.integers(2005, 2021))
        out = recommend(seeds, exclude=seeds, category=label, year_from=y0, year_to=y0 + 2, k=args.k, store=store, engine=engine)
        for p in out["results"]:
            checked += 1
            bad += not (label in p["labels"] and y0 <= int(p["v1"][:4]) <= y0 + 2 and p["row"] not in seeds)

    if rows:
        print(f"\n## E8 推薦論文\n\n檢查 {checked:,} 筆結果（不含已收藏、不重複、符合類別與年份），違反 {bad} 筆。\n")
        print("| 收藏的組成 | 做法 | 組數 | 少數主題的比例 | 完全沒有少數主題的組 | 6 篇收藏中有對應結果的篇數 | 與最近收藏的平均相似度 | p50 ms | p95 ms |")
        print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for name in ("3＋3", "5＋1"):
        for how in ("rrf", "centroid"):
            r = [x for x in rows if x["split"] == name and x["how"] == how]
            if r:
                a = {k: np.array([x[k] for x in r]) for k in ("minor", "covered", "sim", "ms")}
                print(f"| {name} | {how} | {len(r)} | {a['minor'].mean():.1%} | {(a['minor'] == 0).mean():.0%} | {a['covered'].mean():.2f} | "
                      f"{a['sim'].mean():.3f} | {np.percentile(a['ms'], 50):.0f} | {np.percentile(a['ms'], 95):.0f} |")
    speed(store, engine, rng, "cs.CL" if "cs.CL" in labels else labels[0])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

"""推薦論文：以收藏的論文為查詢，在 filter 內找相近、但還沒收藏的論文。

1. filter：類別、年份（與文字搜尋相同），再加 `{"not": {"rows": ...}}` 排除已收藏的列。
   排除寫在 filter 裡（pre-filter），不是查完再丟掉，所以收藏再多也不會讓結果變少。
2. 每篇收藏的向量各查一次 filtered ANN（預設引擎 "router"），不先平均成一個向量：
   收藏常橫跨幾個主題，平均後的重心可能落在哪個主題都不像的地方。
3. 合併：先依「在各份名單裡最好的名次」排，各篇收藏的第 1 名在前，接著是第 2 名……；名次相同時，
   Reciprocal Rank Fusion 分數高的在前（同時接近多篇收藏）。只用 RRF 的話，收藏較多的主題會佔滿前面，
   只收藏一篇的主題常常完全不出現（比較見 scripts/eval_recommend.py）。
4. 去掉與查詢論文同名、以及結果中重複的標題或 arXiv ID。

回傳 {"query": QueryInfo + {"purpose": "recommend", "seeds": [row]}, "seeds": [{"row","title"}],
"results": [Paper + {"best_rank", "similarity", "near": [{"row","similarity"}], "near_count"}]}；
near 是名單裡有這篇的收藏（相似度由高到低，最多 NEAR 篇，總數是 near_count），similarity 是其中最高的一個，
best_rank 是它在這些名單裡最好的名次。
"""
from __future__ import annotations

import time

import numpy as np

from app.backend.data.store import clean_text
from app.backend.services.search import build_filter, rrf
from app.backend.services.vertical import normalize_title

MAX_SEEDS = 12         # 查詢次數上限；呼叫端給最近收藏的
MAX_EXCLUDE = 5000
MAX_K = 50
MARGIN = 10            # 每次多取幾筆，給同名去重用
NEAR = 3               # 每篇結果列出幾篇相近的收藏


def recommend(seeds: list[int], exclude: list[int] = (), category: str | None = None, year_from: int | None = None,
              year_to: int | None = None, k: int = 20, engine=None, store=None) -> dict:
    """參數不合法 raise ValueError；row 超出範圍 raise IndexError。"""
    t0 = time.perf_counter()
    if store is None:
        from app.backend.data.store import get_store
        store = get_store()
    seeds = list(dict.fromkeys(int(r) for r in seeds))
    if not 1 <= len(seeds) <= MAX_SEEDS:
        raise ValueError(f"seeds must contain 1-{MAX_SEEDS} rows")
    if any(not 0 <= r < store.n for r in seeds):
        raise IndexError(f"seed row out of range [0, {store.n})")
    if not 1 <= int(k) <= MAX_K:
        raise ValueError(f"k must be in [1, {MAX_K}]")
    if category is not None and category not in store.label_index:
        raise ValueError(f"unknown category {category!r}")
    if year_from is not None and year_to is not None and year_from > year_to:
        raise ValueError("year_from must be <= year_to")
    if engine is None or isinstance(engine, str):
        from app.backend.engine.base import get_engine
        engine = get_engine(engine or "router")

    skip = sorted({*seeds, *(int(r) for r in exclude if 0 <= int(r) < store.n)})
    base = build_filter(category, year_from, year_to)
    flt = {"and": [*(base["and"] if base else []), {"not": {"rows": {"match": {"any": skip}}}}]}

    k, fetch = int(k), int(k) + MARGIN
    many = getattr(engine, "search_many", None)      # 有批次版的引擎一次查完：filter 只算一次，向量只掃一遍
    found = many(store.X[seeds], flt, fetch) if many else [engine.search(store.X[s], flt, fetch) for s in seeds]
    near: dict[int, list[tuple[float, int]]] = {}
    best: dict[int, int] = {}
    for s, res in zip(seeds, found):
        for rank, (r, sim) in enumerate(zip(res.rows.tolist(), res.scores.tolist()), start=1):
            near.setdefault(r, []).append((sim, s))
            best[r] = min(rank, best.get(r, rank))
    rows, fused = rrf([res.rows for res in found])
    order = np.lexsort((rows, -fused, [best[r] for r in rows.tolist()]))

    titles = {s: clean_text(store.payload(s).get("title")) for s in seeds}
    seen = {normalize_title(t) for t in titles.values()}
    seen_id = {store.arxiv_id(s) for s in seeds}
    keep: list[int] = []
    for r in rows[order].tolist():
        if len(keep) >= k:
            break
        title, aid = normalize_title(store.payload(r).get("title")), store.arxiv_id(r)
        if (title and title in seen) or aid in seen_id:
            continue
        seen.add(title)
        seen_id.add(aid)
        keep.append(r)

    results = store.papers(keep, abstract=False)
    for p, r in zip(results, keep):
        close = sorted(near[r], key=lambda x: (-x[0], x[1]))
        p["best_rank"] = best[r]
        p["similarity"] = round(close[0][0], 4)
        p["near"] = [{"row": s, "similarity": round(sim, 4)} for sim, s in close[:NEAR]]
        p["near_count"] = len(close)
    query = {
        "purpose": "recommend",
        "vector": f"{len(seeds)} saved papers, one search each (rows {', '.join(map(str, seeds))})",
        "seeds": seeds,
        "excluded": len(skip),
        "filter": flt,
        "eligible": int(found[0].eligible),
        "k": fetch,
        "requested_k": k,
        "engine": found[0].engine,
        "ann_latency_ms": round(sum(res.latency_ms for res in found), 1),
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "source": "live",
    }
    return {"query": query, "seeds": [{"row": s, "title": titles[s]} for s in seeds], "results": results}

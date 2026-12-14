"""文字搜尋服務：模糊的標題詞比對 ＋ filtered ANN，兩者用 Reciprocal Rank Fusion 合併。

流程（`search(text, category, year_from, year_to, k)`）：
1. filter：類別（`labels.match.value`）與年份（`v1_ts` 的 [year_from 1/1, year_to+1 1/1)），
   用 `eligible_rows` 先算出符合的列（pre-filter）。
2. 詞比對：`TitleIndex.search(text, elig)`——拼錯容錯、前綴補全、BM25；只在符合的列中取前 LEX_TOP 名。
3. 查詢向量：有 sentence-transformers 就直接編碼文字（與資料同一個模型）；否則取「全資料」的詞比對
   前 ANCHOR_M 名的向量依分數加權平均（錨點質心）。錨點不受 filter 限制，因為它代表的是文字的語意，
   filter 只限制要找的論文。
4. filtered ANN：`engine.search(vec, filter, VEC_TOP)`，預設引擎 "router"（engine/router.py）。
5. RRF：score = Σ 1 / (RRF_K + rank)，兩份清單都出現的論文排在前面；同分依 row 小者在前。

回傳：`{"query": QueryInfo + {"purpose": "search", "text", "mode", "terms", "corrections", ...},
"results": [Paper + {"score", "similarity", "lexical", "lexical_rank", "vector_rank"}]}`。
"""
from __future__ import annotations

import time

import numpy as np

from app.backend.engine.lexical import get_title_index
from app.backend.services.timeline import year_bounds

LEX_TOP = 200          # 詞比對取幾名參與融合
VEC_TOP = 200          # 向量搜尋取幾名參與融合
ANCHOR_M = 20          # 錨點質心用幾篇
RRF_K = 60
MAX_TEXT = 200
MAX_K = 100


def default_engine() -> str:
    return "router"


def build_filter(category: str | None, year_from: int | None, year_to: int | None) -> dict | None:
    conds: list[dict] = []
    if category:
        conds.append({"labels": {"match": {"value": category}}})
    rng: dict[str, int] = {}
    if year_from is not None:
        rng["gte"] = year_bounds(int(year_from))[0]
    if year_to is not None:
        rng["lt"] = year_bounds(int(year_to))[1]
    if rng:
        conds.append({"v1_ts": {"range": rng}})
    return {"and": conds} if conds else None


def anchor_vector(store, rows: np.ndarray, scores: np.ndarray) -> np.ndarray | None:
    """前幾名詞比對結果的向量，依分數加權平均後 L2 正規化；沒有命中回 None。"""
    if len(rows) == 0:
        return None
    w = np.asarray(scores, dtype=np.float64)
    w = w / w.max() if w.max() > 0 else np.ones_like(w)
    v = (store.X[np.asarray(rows)].astype(np.float64) * w[:, None]).sum(0)
    n = np.linalg.norm(v)
    return (v / n).astype(np.float32) if n > 0 else None


def rrf(lists: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """Reciprocal Rank Fusion；回傳 (rows, scores)，分數降冪、同分 row 升冪。"""
    acc: dict[int, float] = {}
    for rows in lists:
        for rank, r in enumerate(rows.tolist(), start=1):
            acc[r] = acc.get(r, 0.0) + 1.0 / (RRF_K + rank)
    if not acc:
        return np.empty(0, np.int64), np.empty(0, np.float64)
    rows = np.fromiter(acc.keys(), dtype=np.int64, count=len(acc))
    s = np.fromiter(acc.values(), dtype=np.float64, count=len(acc))
    o = np.lexsort((rows, -s))
    return rows[o], s[o]


def search(text: str, category: str | None = None, year_from: int | None = None, year_to: int | None = None,
           k: int = 20, engine: str | None = None, store=None, index=None, encoder=None) -> dict:
    """文字搜尋；參數不合法 raise ValueError，標題索引不存在 raise SearchIndexMissing。"""
    t0 = time.perf_counter()
    if store is None:
        from app.backend.data.store import get_store
        store = get_store()
    from app.backend.engine.base import get_engine
    from app.backend.engine.filters import eligible_rows

    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("text must not be empty")
    if len(text) > MAX_TEXT:
        raise ValueError(f"text longer than {MAX_TEXT} characters")
    k = int(k)
    if not 1 <= k <= MAX_K:
        raise ValueError(f"k must be in [1, {MAX_K}]")
    if category is not None and category not in store.label_index:
        raise ValueError(f"unknown category {category!r}")
    if year_from is not None and year_to is not None and year_from > year_to:
        raise ValueError("year_from must be <= year_to")

    index = get_title_index(store) if index is None else index
    flt = build_filter(category, year_from, year_to)
    elig = eligible_rows(store, flt)
    eligible = store.n if elig is None else int(len(elig))

    # 1) 詞比對（filter 內）
    terms = index.analyze(text)
    lex = index.search(text, elig, top=LEX_TOP, terms=terms)

    # 2) 查詢向量：編碼器，否則錨點質心（全資料的詞比對）
    if encoder is None:
        from app.backend.services import embed
        encoder = embed.encode
    vec = encoder(text)
    vec_src = "encoder"
    anchor_n = 0
    if vec is None:
        glob = lex if elig is None else index.search(text, None, top=ANCHOR_M, terms=terms)
        anchor_n = min(ANCHOR_M, len(glob.rows))
        vec = anchor_vector(store, glob.rows[:ANCHOR_M], glob.scores[:ANCHOR_M])
        vec_src = "anchor"

    # 3) filtered ANN
    eng = engine or default_engine()
    if isinstance(eng, str):
        eng = get_engine(eng)
    engine_name = eng.name
    vres = None
    if vec is not None and eligible > 0:
        vres = eng.search(vec, flt, VEC_TOP)

    # 4) 融合
    lists = [lex.rows] + ([vres.rows] if vres is not None else [])
    rows, fused = rrf(lists)
    rows, fused = rows[:k], fused[:k]
    mode = "hybrid" if vres is not None and len(lex.rows) else ("vector" if vres is not None else "lexical")

    lex_rank = {int(r): i + 1 for i, r in enumerate(lex.rows.tolist())}
    lex_score = {int(r): float(s) for r, s in zip(lex.rows.tolist(), lex.scores.tolist())}
    vec_rank = {int(r): i + 1 for i, r in enumerate(vres.rows.tolist())} if vres is not None else {}
    sims = (store.X[rows] @ vec) if (vec is not None and len(rows)) else None

    papers = store.papers(rows.tolist(), abstract=False)
    for i, p in enumerate(papers):
        r = p["row"]
        p["score"] = round(float(fused[i]), 6)
        p["similarity"] = None if sims is None else round(float(sims[i]), 4)
        p["lexical"] = round(lex_score[r], 4) if r in lex_score else None
        p["lexical_rank"] = lex_rank.get(r)
        p["vector_rank"] = vec_rank.get(r)

    if vec is None:
        vector_desc = f"text: {text} (no vector: no title matched)"
    elif vec_src == "encoder":
        vector_desc = f"text: {text} (all-MiniLM-L6-v2)"
    else:
        vector_desc = f"text: {text} (anchor centroid of {anchor_n} title matches)"
    query = {
        "purpose": "search",
        "text": text,
        "mode": mode,
        "vector": vector_desc,
        "vector_source": vec_src if vec is not None else None,
        "filter": flt,
        "eligible": eligible,
        "k": k,
        "engine": vres.engine if vres is not None else engine_name,
        "ann_latency_ms": round(vres.latency_ms, 1) if vres is not None else None,
        "lexical_matched": lex.matched,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "source": "live",
        "terms": [{"token": t.token, "prefix": t.prefix,
                   "variants": [{"word": w, "sim": round(s, 2), "df": df} for w, s, df in t.variants]}
                  for t in terms],
        "corrections": [{"from": t.token, "to": t.correction} for t in terms if t.correction],
    }
    return {"query": query, "results": papers}

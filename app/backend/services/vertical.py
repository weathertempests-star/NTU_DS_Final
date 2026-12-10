"""縱向查詢服務（WP4）：以種子論文的向量為查詢，前後各做一次 filtered exact top-k。

- 前人研究（before）：`v1_ts < 種子`；後續發展（after）：`v1_ts > 種子`。
  與種子同一秒投稿的論文兩欄都不出現（嚴格不等式），種子本身也因此不會被查到。
- 範圍：`all` 只篩時間；`category` 再加一個類別條件，類別取 `scope_value`，未給時用種子的第一個 label。
- 去重：依相似度由高到低逐筆檢查，移除
  1. 種子本身（防呆；時間條件已排除）；
  2. 正規化標題（轉小寫、只留英數字）與種子相同者（例如 2022 年另一篇 *Generative Adversarial Networks*）；
  3. arXiv id 與種子或前面已收錄結果重複者；
  4. 對應到與種子、或與前面已收錄結果同一個 OpenAlex work 者（`openalex.store.get_work`，
     延遲 import；模組不存在、表不存在或出錯時略過這一項）。
- 補抓：去重後不足 k 筆、且符合條件的列還沒抓完時，把候選數加倍再查一次（上限 MAX_CANDIDATES）。
- 每筆結果附上 importance（`DataStore.papers` 已附）與引用證據（`openalex.store.citation_evidence`，
  不可用時為 null），每欄附 QueryInfo（送給引擎的 filter JSON 原樣回傳）。

回傳格式見 docs/contracts/part-d.md 的 `POST /vertical`；每欄另外附 `dropped`（被去重的列與原因）、
`exhausted`（符合條件的列已全部看過，不足 k 筆是因為資料本身不夠）。
"""
from __future__ import annotations

import time
from typing import Callable

MAX_CANDIDATES = 400          # 單次向引擎要的候選數上限
SCOPES = ("all", "category")

# 去重原因（回傳在 dropped[].reason）
DROP_SEED = "seed"
DROP_TITLE = "same_title_as_seed"
DROP_ARXIV = "duplicate_arxiv_id"
DROP_OPENALEX = "same_openalex_work"

NO_EVIDENCE = {"cites_seed": None, "cited_by_seed": None}


def normalize_title(title) -> str:
    """標題正規化：轉小寫、只保留英數字（含其他語系的字母數字），用來判斷「同名論文」。"""
    return "".join(ch for ch in str(title or "").lower() if ch.isalnum())


# ---- OpenAlex（選用，延遲 import）----

def _openalex_get_work() -> Callable[[int], dict | None] | None:
    try:
        from app.backend.openalex.store import get_work
    except ImportError:
        return None
    return get_work


def _openalex_citation_evidence() -> Callable | None:
    try:
        from app.backend.openalex.store import citation_evidence
    except ImportError:
        return None
    return citation_evidence


class _WorkIds:
    """row → OpenAlex work id 的快取（只認 status = ok 的資料）；不可用時一律回 None。"""

    def __init__(self):
        self._get = _openalex_get_work()
        self._cache: dict[int, str | None] = {}

    def __call__(self, row: int) -> str | None:
        row = int(row)
        if row not in self._cache:
            wid = None
            if self._get is not None:
                try:
                    w = self._get(row)
                except Exception:
                    w = None
                if w and w.get("status") == "ok" and w.get("openalex_id"):
                    wid = str(w["openalex_id"])
            self._cache[row] = wid
        return self._cache[row]


def _evidence(seed_row: int, rows: list[int]) -> dict[int, dict]:
    fn = _openalex_citation_evidence()
    if fn is None or not rows:
        return {}
    try:
        return fn(seed_row, rows) or {}
    except Exception:
        return {}


# ---- filter ----

def build_filter(direction: str, t0: int, category: str | None) -> dict:
    """送給引擎的 filter（Qdrant 風格）。direction 是 "before"（lt）或 "after"（gt）。"""
    op = {"before": "lt", "after": "gt"}[direction]
    conds: list[dict] = [{"v1_ts": {"range": {op: int(t0)}}}]
    if category is not None:
        conds.append({"labels": {"match": {"value": category}}})
    return {"and": conds}


def resolve_category(store, seed_row: int, scope: str, scope_value: str | None) -> str | None:
    """範圍 → 類別；`all` 回 None。未知類別或種子沒有 label 時 raise ValueError。"""
    if scope not in SCOPES:
        raise ValueError(f"unknown scope {scope!r}; expected one of {SCOPES}")
    if scope == "all":
        return None
    if scope_value:
        cat = str(scope_value)
    else:
        j = int(store.first_label[seed_row])
        if j < 0:
            raise ValueError(f"seed row {seed_row} has no label; give scope_value")
        cat = store.labels_vocab[j]
    if cat not in store.label_index:
        raise ValueError(f"unknown category {cat!r}")
    return cat


# ---- 單欄查詢 ----

def _column(store, engine, seed_row: int, seed_title_norm: str, seed_arxiv: str,
            seed_work: str | None, work_ids: _WorkIds, flt: dict, k: int, candidates: int) -> dict:
    q = store.X[seed_row]
    fetch = min(max(int(candidates), k), MAX_CANDIDATES)
    title_cache: dict[int, str] = {}
    total_ms = 0.0
    rounds = 0
    while True:
        res = engine.search(q, flt, fetch)
        rounds += 1
        total_ms += float(res.latency_ms)

        kept: list[tuple[int, float]] = []
        dropped: list[dict] = []
        seen_arxiv = {seed_arxiv}
        seen_work = {seed_work} if seed_work else set()
        for r, s in zip(res.rows.tolist(), res.scores.tolist()):
            if len(kept) >= k:
                break
            if r == seed_row:
                dropped.append({"row": r, "reason": DROP_SEED})
                continue
            if r not in title_cache:
                title_cache[r] = normalize_title(store.payload(r).get("title"))
            if seed_title_norm and title_cache[r] == seed_title_norm:
                dropped.append({"row": r, "reason": DROP_TITLE})
                continue
            aid = store.arxiv_id(r)
            if aid in seen_arxiv:
                dropped.append({"row": r, "reason": DROP_ARXIV})
                continue
            wid = work_ids(r)
            if wid is not None and wid in seen_work:
                dropped.append({"row": r, "reason": DROP_OPENALEX})
                continue
            kept.append((r, s))
            seen_arxiv.add(aid)
            if wid is not None:
                seen_work.add(wid)

        exhausted = len(res.rows) >= res.eligible
        if len(kept) >= k or exhausted or fetch >= MAX_CANDIDATES:
            break
        fetch = min(fetch * 2, MAX_CANDIDATES)

    rows = [r for r, _ in kept]
    papers = store.papers(rows, abstract=False)
    ev = _evidence(seed_row, rows)
    results = []
    for p, (r, s) in zip(papers, kept):
        p["similarity"] = round(float(s), 6)
        p["evidence"] = dict(ev.get(r) or NO_EVIDENCE)
        results.append(p)

    query = {
        "vector": f"seed row {seed_row}",
        "filter": flt,
        "eligible": int(res.eligible),
        "k": int(fetch),                      # 最後一次送給引擎的 k（候選數）
        "requested_k": int(k),
        "rounds": rounds,
        "engine": res.engine,
        "latency_ms": round(total_ms, 3),     # 所有回合的引擎時間總和
        "source": "live",
    }
    return {"query": query, "results": results, "dropped": dropped, "exhausted": bool(exhausted)}


# ---- 對外 ----

def vertical(seed_row: int, scope: str = "all", scope_value: str | None = None, k: int = 10,
             candidates: int = 30, engine: str | object = "exact", store=None) -> dict:
    """縱向查詢。store／engine 可注入（測試用）；engine 為字串時用 `get_engine(name)`。

    seed_row 超出範圍 raise IndexError；參數不合法或種子沒有 v1 時間 raise ValueError。
    """
    # 引擎先解析：注入 store 時，名稱 "exact" 要用該 store 建引擎；
    # 直接用 get_engine("exact") 會拿到綁全域單例的引擎（可能載入全量資料，結果也對不上注入的 store）。
    from app.backend.services.timeline import _get_engine
    engine = _get_engine(engine, store)
    if store is None:
        from app.backend.data.store import get_store
        store = get_store()

    seed_row = int(seed_row)
    if not 0 <= seed_row < store.n:
        raise IndexError(f"row {seed_row} out of range [0, {store.n})")
    k = int(k)
    if k < 1 or k > MAX_CANDIDATES:
        raise ValueError(f"k must be in [1, {MAX_CANDIDATES}]")
    if int(candidates) < 1:
        raise ValueError("candidates must be >= 1")
    t0 = int(store.v1_ts[seed_row])
    if t0 < 0:
        raise ValueError(f"seed row {seed_row} has no v1 timestamp")
    category = resolve_category(store, seed_row, scope, scope_value)

    seed = store.paper(seed_row, abstract=True)
    seed_title_norm = normalize_title(seed["title"])
    work_ids = _WorkIds()
    seed_work = work_ids(seed_row)

    t_start = time.perf_counter()
    out = {"seed": seed, "scope": {"scope": scope, "category": category}}
    for direction in ("before", "after"):
        flt = build_filter(direction, t0, category)
        out[direction] = _column(store, engine, seed_row, seed_title_norm, seed["arxiv_id"],
                                 seed_work, work_ids, flt, k, candidates)
    out["total_ms"] = round((time.perf_counter() - t_start) * 1000, 3)
    return out


def check_result_invariants(store, out: dict) -> list[str]:
    """檢查回傳是否滿足時間與範圍條件、沒有被去重的列（測試與評估用）；回傳違規說明清單。"""
    errs = []
    seed = out["seed"]
    t0 = seed["v1_ts"]
    cat = out["scope"]["category"]
    seed_norm = normalize_title(seed["title"])
    for direction in ("before", "after"):
        col = out[direction]
        ids = [p["arxiv_id"] for p in col["results"]]
        if len(set(ids)) != len(ids) or seed["arxiv_id"] in ids:
            errs.append(f"{direction}: duplicate arxiv id")
        for p in col["results"]:
            r = p["row"]
            ts = int(store.v1_ts[r])
            if (direction == "before" and not 0 <= ts < t0) or (direction == "after" and not ts > t0):
                errs.append(f"{direction}: row {r} v1_ts {ts} vs seed {t0}")
            if cat is not None and cat not in p["labels"]:
                errs.append(f"{direction}: row {r} lacks label {cat}")
            if r == seed["row"]:
                errs.append(f"{direction}: seed returned")
            if seed_norm and normalize_title(p["title"]) == seed_norm:
                errs.append(f"{direction}: row {r} has the seed's title")
        sims = [p["similarity"] for p in col["results"]]
        if any(a < b for a, b in zip(sims, sims[1:])):
            errs.append(f"{direction}: similarities not descending")
    return errs


__all__ = ["vertical", "normalize_title", "build_filter", "resolve_category",
           "check_result_invariants", "MAX_CANDIDATES"]

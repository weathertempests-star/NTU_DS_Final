"""時間軸服務（WP3）：類別清單、逐年篇數與主題轉向強度、每年代表論文。

年份一律依 v1 投稿時間（`v1_ts`，UTC）；缺值（−1）的論文不計入任何一年。

主題轉向強度（topic shift，與 analysis/timeline_shift.py 同一個定義，但排列次數 30 → 1,000）：
  obs   = 1 − cos(重心_{prev}, 重心_y)，重心 = 該年向量的平均（向量已 L2 normalize）
  null  = 把兩年的論文混在一起、隨機分成同樣大小兩組，重算上式；重複 B 次的平均
  ratio = obs / null；> 1 代表轉向超過抽樣雜訊
  p     = (1 + #{null_b ≥ obs}) / (B + 1)（單尾，含觀測值本身，永遠 > 0）
prev 是「實際比較的前一年」：篇數少於 MIN_PER_YEAR 的年份不算重心，直接跳過，
所以 prev_year 不一定是 y − 1。

排列檢定的向量化：一次排列 = 一個 0/1 指示向量 m（剛好 n1 個 1），
第一組的向量和 S1 = m @ P、第二組 S2 = T − S1（T = 全部的和）；
重心方向與向量和相同，所以 gap = 1 − cos(S1, S2)。B 次排列合成一個 (B, n) 指示矩陣，
一次矩陣乘法就算完（分批避免記憶體過大）。

結果快取在磁碟 `<DATA_CACHE_DIR>/timeline/`（JSON，鍵包含資料簽章與參數，資料或參數變了會自動重算），
行程內也有一層記憶體快取。

batch2（契約 C1）在排列檢定結果之上合併三樣東西（不改排列檢定與 CACHE_VERSION）：
  shift.level：major = ratio ≥ 3 且 p ≤ 0.01；moderate = ratio ≥ 1.5 且 p ≤ 0.05；其他 stable
  shift.terms：與 prev_year 比較的轉變詞；eras：依明顯轉向切出的時期（都在 services/terms.py，另有快取）
"""
from __future__ import annotations

import calendar
import copy
import hashlib
import json
import os
import re
import threading
import time
import zlib
from pathlib import Path

import numpy as np

from app.backend.services import terms as terms_svc

MIN_PER_YEAR = 20                  # 少於這個篇數的年份不算重心、不參與 shift（類別）
AUTHOR_MIN_PER_YEAR = 5            # 作者時間軸用的門檻：一位作者一年很少超過 20 篇
N_PERM = 1000                       # 排列檢定次數
PERM_SEED = 20261210                # 排列檢定的亂數種子（再與實體、年份混合）
PERM_BATCH = 250                    # 每批排列數（指示矩陣大小 = PERM_BATCH × 兩年篇數）
INCOMPLETE_YEARS = frozenset({2022})  # 資料快照只到 2022 年中，該年篇數不完整
CACHE_VERSION = 1                   # 計算方式改變時加一，舊快取自動失效（只管排列檢定；詞另有 TERMS_VERSION）
ENTITY_TYPES = ("category", "author")
MAJOR_RATIO, MAJOR_P = 3.0, 0.01        # 轉向程度「明顯轉向」
MODERATE_RATIO, MODERATE_P = 1.5, 0.05  # 轉向程度「有變化」

_mem_cache: dict[tuple, dict] = {}
_key_locks: dict[tuple, threading.Lock] = {}
_locks_guard = threading.Lock()


class EntityNotFound(LookupError):
    """實體不存在（未知類別）或該年沒有論文；API 轉成 404。"""


# ---------------------------------------------------------------- 共用小工具

def ts_years(ts: np.ndarray) -> np.ndarray:
    """UTC 秒 → 西元年（int64）；呼叫端要先去掉缺值（< 0）。"""
    ts = np.asarray(ts, dtype=np.int64)
    return ts.astype("datetime64[s]").astype("datetime64[Y]").astype(np.int64) + 1970


def year_bounds(year: int) -> tuple[int, int]:
    """該年的 UTC 秒區間 [start, end)。"""
    return calendar.timegm((year, 1, 1, 0, 0, 0)), calendar.timegm((year + 1, 1, 1, 0, 0, 0))


def unit(v: np.ndarray) -> np.ndarray:
    """L2 normalize（向量或矩陣每一列）；零向量保持為零。"""
    v = np.asarray(v, dtype=np.float64)
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n == 0, 1.0, n)


def _get_store(store):
    if store is not None:
        return store
    from app.backend.data.store import get_store
    return get_store()


def _get_engine(engine, store):
    """engine 可以是名稱（"exact"…）或引擎物件；名稱 "exact" 且有指定 store 時用該 store 建一個。"""
    if engine is None:
        engine = "exact"
    if not isinstance(engine, str):
        return engine
    from app.backend.engine.base import get_engine
    from app.backend.data.store import get_store, is_loaded
    if engine == "exact" and store is not None and not (is_loaded() and get_store() is store):
        from app.backend.engine.exact import ExactEngine
        return ExactEngine(store)
    return get_engine(engine)


# ---------------------------------------------------------------- 實體

def entity_rows(store, entity_type: str, entity_id: str) -> tuple[np.ndarray, dict]:
    """實體的所有論文 rows（int64、遞增）與給 filter 用的條件。

    category：labels 任一個符合即可，與 analysis/ 的定義相同；entity_id 是類別名稱。
    author：entity_id 是 OpenAlex 作者 ID（A 開頭），列由作者索引（data/authors.py）取得。
    """
    if entity_type not in ENTITY_TYPES:
        raise ValueError(f"unknown entity_type {entity_type!r}; supported: {list(ENTITY_TYPES)}")
    if entity_type == "author":
        from app.backend.data.authors import get_author_index
        rows = get_author_index(store).rows_of(entity_id)
        if not len(rows):
            raise EntityNotFound(f"unknown author {entity_id!r}")
        return np.asarray(rows, dtype=np.int64), {"authors": {"match": {"value": entity_id}}}
    if entity_id not in store.label_index:
        raise EntityNotFound(f"unknown category {entity_id!r}")
    rows = np.asarray(store.label_rows(entity_id), dtype=np.int64)
    return rows, {"labels": {"match": {"value": entity_id}}}


def entity_label(store, entity_type: str, entity_id: str) -> str:
    """畫面顯示用的名稱：類別就是代號，作者是姓名。"""
    if entity_type != "author":
        return entity_id
    from app.backend.data.authors import get_author_index
    idx = get_author_index(store)
    return idx.names[idx.position(entity_id)] or entity_id


def _rows_by_year(store, rows: np.ndarray) -> dict[int, np.ndarray]:
    """{年份: 該年 rows（遞增）}；v1 缺值的列丟掉。"""
    ts = store.v1_ts[rows]
    ok = ts >= 0
    rows, years = rows[ok], ts_years(ts[ok])
    order = np.argsort(years, kind="stable")          # rows 原本遞增，stable 排序後每年內仍遞增
    rows, years = rows[order], years[order]
    uniq, start = np.unique(years, return_index=True)
    bounds = list(start) + [len(rows)]
    return {int(y): rows[bounds[i]:bounds[i + 1]] for i, y in enumerate(uniq)}


# ---------------------------------------------------------------- /categories

def categories(q: str | None = None, store=None, limit: int | None = None) -> list[dict]:
    """[{"label","count"}]，依篇數降冪（同篇數依名稱）；q 為不分大小寫的子字串篩選。"""
    store = _get_store(store)
    counts = np.diff(store.labels_indptr)
    out = [{"label": lab, "count": int(c)} for lab, c in zip(store.labels_vocab, counts)]
    if q:
        ql = q.strip().lower()
        out = [d for d in out if ql in d["label"].lower()]
    out.sort(key=lambda d: (-d["count"], d["label"]))
    return out[:limit] if limit else out


# ---------------------------------------------------------------- 排列檢定

def split_gaps(P: np.ndarray, M: np.ndarray) -> np.ndarray:
    """對每個 0/1 指示列 M[b]（第一組），回傳兩組重心的 cosine 距離 1 − cos(S1, S2)。

    P：(n, d) 向量；M：(B, n) 指示矩陣。S1 = M @ P，S2 = 總和 − S1。
    """
    P = np.asarray(P, dtype=np.float32)
    total = P.sum(axis=0, dtype=np.float64)
    S1 = (M.astype(np.float32, copy=False) @ P).astype(np.float64)
    S2 = total[None, :] - S1
    num = np.einsum("ij,ij->i", S1, S2)
    den = np.linalg.norm(S1, axis=1) * np.linalg.norm(S2, axis=1)
    return 1.0 - num / np.where(den == 0, 1.0, den)


def centroid_gap(A: np.ndarray, B: np.ndarray) -> float:
    """兩組向量重心之間的 cosine 距離。"""
    return float(1.0 - unit(np.asarray(A, np.float64).mean(axis=0)) @ unit(np.asarray(B, np.float64).mean(axis=0)))


def permutation_null(A: np.ndarray, B: np.ndarray, n_perm: int, rng: np.random.Generator,
                     batch: int = PERM_BATCH) -> np.ndarray:
    """排列檢定的 null 分佈：B 次把 A、B 混合後隨機分成 |A|、|B| 兩組的重心距離（長度 n_perm）。"""
    P = np.vstack([A, B]).astype(np.float32, copy=False)
    n, n1 = len(P), len(A)
    out = np.empty(n_perm, dtype=np.float64)
    for a in range(0, n_perm, batch):
        b = min(a + batch, n_perm)
        keys = rng.random((b - a, n))
        idx = np.argpartition(keys, n1 - 1, axis=1)[:, :n1]      # 每列隨機選 n1 個（剛好 n1 個）
        M = np.zeros((b - a, n), dtype=np.float32)
        np.put_along_axis(M, idx, 1.0, axis=1)
        out[a:b] = split_gaps(P, M)
    return out


def shift_stats(A: np.ndarray, B: np.ndarray, n_perm: int, rng: np.random.Generator) -> dict:
    """單一年份對（prev=A、y=B）的 obs、null（平均）、ratio、p。"""
    obs = centroid_gap(A, B)
    null = permutation_null(A, B, n_perm, rng)
    null_mean = float(null.mean())
    p = (1 + int(np.count_nonzero(null >= obs))) / (n_perm + 1)
    return {"obs": round(obs, 6), "null": round(null_mean, 6),
            "ratio": round(obs / null_mean, 3) if null_mean > 0 else None,
            "p": round(p, 6), "null_sd": round(float(null.std()), 6)}


def _perm_rng(entity_type: str, entity_id: str, year: int, seed: int) -> np.random.Generator:
    """每個（實體、年份）各自固定的亂數流：結果可重現，也與其他年份的計算順序無關。"""
    tag = zlib.crc32(f"{entity_type}:{entity_id}".encode("utf-8"))
    return np.random.default_rng([seed, tag, year])


# ---------------------------------------------------------------- /timeline

def _cache_dir(store, cache_dir) -> Path:
    if cache_dir is not None:
        return Path(cache_dir)
    from app.backend import config
    base = getattr(store, "cache_dir", None) or config.DATA_CACHE_DIR
    return Path(base) / "timeline"


def _cache_file(cache_dir: Path, entity_type: str, entity_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", entity_id)[:80]
    h = hashlib.sha1(entity_id.encode("utf-8")).hexdigest()[:8]
    return cache_dir / f"{entity_type}_{safe}_{h}.json"


def _signature(store, by_year: dict[int, np.ndarray], n_perm: int, min_n: int, seed: int) -> str:
    """資料與參數的簽章：rows、年份分組或參數任何改變都會讓快取失效。"""
    h = hashlib.sha1()
    h.update(json.dumps({"v": CACHE_VERSION, "n": int(store.n), "n_perm": n_perm, "min_n": min_n,
                         "seed": seed, "incomplete": sorted(INCOMPLETE_YEARS)}).encode())
    for y in sorted(by_year):
        h.update(str(y).encode())
        h.update(np.ascontiguousarray(by_year[y], dtype=np.int64).tobytes())
    return h.hexdigest()


def _key_lock(key: tuple) -> threading.Lock:
    with _locks_guard:
        return _key_locks.setdefault(key, threading.Lock())


def _compute_timeline(store, entity_type: str, entity_id: str, by_year: dict[int, np.ndarray],
                      n_perm: int, min_n: int, seed: int) -> list[dict]:
    """逐年篇數與 shift（不含快取邏輯）。"""
    X = store.X
    years = sorted(by_year)
    eligible = [y for y in years if len(by_year[y]) >= min_n]
    shifts: dict[int, dict] = {}
    prev_vecs = None
    for i, y in enumerate(eligible):
        V = X[by_year[y]]
        if i > 0:
            s = shift_stats(prev_vecs, V, n_perm, _perm_rng(entity_type, entity_id, y, seed))
            s["prev_year"] = eligible[i - 1]
            shifts[y] = s
        prev_vecs = V
    return [{"year": y, "count": int(len(by_year[y])), "shift": shifts.get(y),
             "incomplete": y in INCOMPLETE_YEARS} for y in years]


def shift_level(shift: dict | None) -> str | None:
    """轉向程度三級：major／moderate／stable；shift 為 None 時回 None。"""
    if not shift:
        return None
    ratio, p = shift.get("ratio"), shift.get("p")
    if ratio is None or p is None:
        return "stable"
    if ratio >= MAJOR_RATIO and p <= MAJOR_P:
        return "major"
    if ratio >= MODERATE_RATIO and p <= MODERATE_P:
        return "moderate"
    return "stable"


def timeline(entity_type: str, entity_id: str, store=None, n_perm: int = N_PERM,
             min_n: int | None = None, seed: int = PERM_SEED, cache_dir=None,
             use_cache: bool = True, text: str = "title") -> dict:
    """{"entity":{...},"years":[{"year","count","shift"|None,"incomplete"}],"eras":[...]}。

    shift = {"obs","null","ratio","p","prev_year","null_sd","level","terms"}；
    篇數 < min_n 的年份與第一個合格年份為 None。terms = {"down","up"}（各 0–3 個詞），
    eras = [{"from","to","count","label","vs_prev"}]（規則見 services/terms.py）。
    entity.source = "cache"（排列檢定來自磁碟或記憶體快取）或 "live"（本次計算）。
    text = "title_abstract"：轉變詞與時期 label 改用標題＋摘要（services/terms.py），shift 另有 terms_title
    （標題模式的詞）與 abstract_terms（加入摘要後才出現的詞）；轉向強度、程度與時期分界仍來自標題向量。
    entity.text = 實際採用的模式、entity.text_requested = 要求的模式、entity.abstract_status =
    None（標題模式）／"ready"／"missing"（類別太大又沒有預先建好的詞表，退回標題模式）。
    """
    store = _get_store(store)
    rows, _ = entity_rows(store, entity_type, entity_id)
    if min_n is None:
        min_n = AUTHOR_MIN_PER_YEAR if entity_type == "author" else MIN_PER_YEAR
    by_year = _rows_by_year(store, rows)
    sig = _signature(store, by_year, n_perm, min_n, seed)
    cdir = _cache_dir(store, cache_dir)
    key = (str(cdir), entity_type, entity_id, sig)
    t0 = time.perf_counter()

    with _key_lock(key):
        years, source = None, "live"
        if use_cache:
            if key in _mem_cache:
                years, source = _mem_cache[key], "cache"
            else:
                path = _cache_file(cdir, entity_type, entity_id)
                try:
                    cached = json.loads(path.read_text(encoding="utf-8"))
                    if cached.get("signature") == sig:
                        years, source = cached["years"], "cache"
                except (OSError, ValueError, KeyError):
                    pass
        if years is None:
            years = _compute_timeline(store, entity_type, entity_id, by_year, n_perm, min_n, seed)
            if use_cache:
                _write_cache(_cache_file(cdir, entity_type, entity_id),
                             {"signature": sig, "entity_type": entity_type, "entity_id": entity_id,
                              "n_perm": n_perm, "min_n": min_n, "seed": seed, "years": years})
        if use_cache:
            _mem_cache[key] = years

    # 深拷貝：years 與記憶體快取共用，巢狀的 shift dict 被呼叫端改到會污染之後的回應
    years = copy.deepcopy(years)
    for y in years:
        if y["shift"] is not None:
            y["shift"]["level"] = shift_level(y["shift"])
    extra = terms_svc.timeline_terms(store, entity_type, entity_id, by_year, years, cdir, use_cache=use_cache,
                                     text=text)
    for y in years:
        if y["shift"] is not None:
            t = extra["years"].get(str(y["year"])) or {"down": [], "up": []}
            y["shift"]["terms"] = {"down": t.get("down", []), "up": t.get("up", [])}
            if "terms_title" in t:
                y["shift"]["terms_title"] = t["terms_title"]
                y["shift"]["abstract_terms"] = t["abstract_terms"]

    entity = {"type": entity_type, "id": entity_id, "label": entity_label(store, entity_type, entity_id),
              "count": int(len(rows)), "compare_min_papers": terms_svc.compare_min_papers(entity_type),
              "dated": int(sum(len(r) for r in by_year.values())),
              "n_perm": n_perm, "min_papers": min_n, "source": source,
              "text": extra["text"], "text_requested": text, "abstract_status": extra["abstract_status"],
              "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}
    if entity_type == "author":
        from app.backend.services.authors import describe
        entity["author"] = describe(store, entity_id)
    return {"entity": entity, "years": years, "eras": extra["eras"]}


def compare(entity_type: str, entity_id: str, a_from: int, a_to: int, b_from: int, b_to: int,
            store=None, text: str = "title", cache_dir=None) -> dict:
    """兩段時間的轉變詞（/timeline/compare）：{"a":{from,to,count},"b":{...},"terms":{"down","up"}}。

    a_to 必須早於 b_from、每段至少 terms.COMPARE_MIN_PAPERS 篇，否則 ValueError（400）；未知類別 EntityNotFound（404）。
    """
    a_from, a_to, b_from, b_to = int(a_from), int(a_to), int(b_from), int(b_to)
    if a_from > a_to or b_from > b_to or a_to >= b_from:
        raise ValueError("ranges must satisfy a_from <= a_to < b_from <= b_to")
    store = _get_store(store)
    rows, _ = entity_rows(store, entity_type, entity_id)
    by_year = _rows_by_year(store, rows)
    return terms_svc.compare(store, entity_type, entity_id, by_year, a_from, a_to, b_from, b_to,
                             text=text, cache_dir=_cache_dir(store, cache_dir))


def _write_cache(path: Path, obj: dict) -> None:
    """原子寫入（先寫暫存檔再 rename）；寫不進去就算了，不影響回應。"""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


# ---------------------------------------------------------------- /timeline/representatives

def year_centroid(store, entity_type: str, entity_id: str, year: int) -> tuple[np.ndarray, int, dict]:
    """(L2-normalized 重心 float32, 該年篇數, 實體條件)；該年沒有論文 raise EntityNotFound。"""
    rows, cond = entity_rows(store, entity_type, entity_id)
    ts = store.v1_ts[rows]
    lo, hi = year_bounds(year)
    yr = rows[(ts >= lo) & (ts < hi)]
    if len(yr) == 0:
        raise EntityNotFound(f"no papers for {entity_type} {entity_id!r} in {year}")
    c = unit(store.X[yr].astype(np.float64).mean(axis=0)).astype(np.float32)
    return c, int(len(yr)), cond


def rerank_by_importance(items: list[dict]) -> list[dict]:
    """依 importance.percentile 降冪重排；percentile 缺的排最後，同分（含都缺）依 similarity 降冪。

    items 需已依語意分數排好（semantic_rank 遞增）；最後用 semantic_rank 打破完全同分。
    """
    def key(d):
        pct = (d.get("importance") or {}).get("percentile")
        missing = pct is None
        return (missing, -(pct or 0.0), -d["similarity"], d["semantic_rank"])
    return sorted(items, key=key)


def representatives(entity_type: str, entity_id: str, year: int, k: int = 5, n_candidates: int = 20,
                    store=None, engine="exact", rank_by: str = "importance",
                    abstract: bool = False) -> dict:
    """某實體某年的代表論文。

    查詢向量 = 該年論文向量的重心（L2 normalize）；filter = 實體條件 AND v1_ts 落在該年；
    用引擎取前 n_candidates 筆，再依 rank_by 重排後回傳前 k 筆：
      - "importance"：OpenAlex 被引百分位（缺的排最後，同分依相似度）
      - "similarity"：維持語意排序
    回傳 {"query": QueryInfo, "results": [Paper + similarity + semantic_rank], "importance_coverage"}。
    importance_coverage = 候選中有 percentile 的比例（候選為空時 0.0）。
    """
    if rank_by not in ("importance", "similarity"):
        raise ValueError(f"rank_by must be 'importance' or 'similarity', got {rank_by!r}")
    k, n_candidates = int(k), int(n_candidates)
    if k <= 0:
        raise ValueError("k must be positive")
    n_candidates = max(n_candidates, k)
    store = _get_store(store)
    q, n_year, cond = year_centroid(store, entity_type, entity_id, int(year))
    lo, hi = year_bounds(int(year))
    flt = {"and": [cond, {"v1_ts": {"range": {"gte": lo, "lt": hi}}}]}

    eng = _get_engine(engine, store)
    res = eng.search(q, flt, n_candidates)
    papers = store.papers(res.rows, abstract=abstract)
    items = []
    for i, (p, s) in enumerate(zip(papers, res.scores)):
        p["similarity"] = round(float(s), 6)
        p["semantic_rank"] = i + 1
        items.append(p)
    have = sum(1 for p in items if (p.get("importance") or {}).get("percentile") is not None)
    coverage = have / len(items) if items else 0.0
    ranked = rerank_by_importance(items) if rank_by == "importance" else items

    label = entity_label(store, entity_type, entity_id)
    query = {"vector": f"centroid {label} {int(year)}", "filter": flt, "eligible": int(res.eligible),
             "k": n_candidates, "engine": res.engine, "latency_ms": round(float(res.latency_ms), 1),
             "source": "live"}
    return {"query": query, "results": ranked[:k], "importance_coverage": round(coverage, 4),
            "entity": {"type": entity_type, "id": entity_id, "label": label}, "year": int(year),
            "year_count": n_year, "rank_by": rank_by}

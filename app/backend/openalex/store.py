"""OpenAlex 離線表的讀取介面（後端呼叫；只讀 SQLite，不連網）。

對外函式見 docs/contracts/part-d.md：get_work、importance、citation_evidence、coverage。
表不存在或沒資料時一律回空值（None／0.0），不丟例外。

重要程度的 percentile 是自算的：同一個 v1 年 × 同一個 first_label、且 status = ok 的論文中，
被引數的百分位（中位排名法：(小於的篇數 + 小於等於的篇數) / (2n)，0–1，同分取平均）。
母體少於 MIN_POPULATION 篇回 None。各組排序後的被引數陣列會快取，資料庫檔案有變動時
（最多每 REFRESH_SECONDS 秒一次）才重建，所以背景抓取期間也能用。
"""
import itertools
import json
import sqlite3
import threading
import time
from pathlib import Path

import numpy as np

from app.backend.openalex import common

MIN_POPULATION = 30
REFRESH_SECONDS = 30.0

_lock = threading.Lock()
_arrays: dict = {}      # {"dir": Path, "key": 每列的組別鍵（無效為 -1）}
_groups: dict = {}      # {"sig": 檔案簽章, "built": 建立時間, "db": Path, "data": {組別鍵: 排序後的 int64 陣列}}


def reset_cache() -> None:
    """清掉快取（測試或換資料目錄時用）。"""
    with _lock:
        _arrays.clear()
        _groups.clear()


def _db_path() -> Path:
    return common.default_db_path()


def _connect() -> sqlite3.Connection | None:
    try:
        return common.open_ro(_db_path())
    except sqlite3.Error:
        return None


def _as_rows(rows) -> list[int]:
    return [int(r) for r in np.asarray(rows, dtype=np.int64).ravel()]


def _fetch(cols: str, rows: list[int]) -> dict[int, tuple]:
    """取指定 rows 的欄位；表不存在或讀取失敗回 {}。cols 的第一欄必須是 row。"""
    if not rows:
        return {}
    con = _connect()
    if con is None:
        return {}
    try:
        cur = con.execute(f"SELECT {cols} FROM works WHERE row IN (SELECT value FROM json_each(?))",
                          (json.dumps(rows),))
        return {r[0]: r for r in cur}
    except sqlite3.Error:
        return {}
    finally:
        con.close()


def get_work(row: int) -> dict | None:
    """單筆 work（authors、refs 已解析成 list）；沒有資料回 None。status 可能是 not_found／error。"""
    rec = _fetch(",".join(common.COLUMNS), [int(row)]).get(int(row))
    if rec is None:
        return None
    w = dict(zip(common.COLUMNS, rec))
    w["authors"] = json.loads(w.pop("authors_json") or "[]")
    w["refs"] = json.loads(w.pop("refs_json") or "[]")
    return w


# ---- 重要程度 ----

def _group_keys() -> np.ndarray | None:
    """每列的組別鍵 = v1 年 × 1000 + first_label；v1 缺值或無 label 為 -1。"""
    cdir = common.cache_dir()
    if _arrays.get("dir") == cdir:
        return _arrays["key"]
    try:
        v1 = np.load(cdir / "v1_ts.npy")
        fl = np.load(cdir / "first_label.npy").astype(np.int64)
    except OSError:
        return None
    year = v1.astype("datetime64[s]").astype("datetime64[Y]").astype(np.int64) + 1970
    key = np.where((v1 >= 0) & (fl >= 0), year * 1000 + fl, -1)
    _arrays.update(dir=cdir, key=key)
    return key


def _signature(db: Path):
    out = []
    for p in (db, db.with_name(db.name + "-wal")):
        try:
            st = p.stat()
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return tuple(out)


def _build_groups(db: Path, key: np.ndarray) -> dict[int, np.ndarray]:
    con = _connect()
    if con is None:
        return {}
    try:
        # 用 fromiter 串流讀取，不先 fetchall 成 Python tuple 清單（全量時約數百 MB 的暫時記憶體）。
        cur = con.execute(
            "SELECT row, cited_by_count FROM works WHERE status='ok' AND cited_by_count IS NOT NULL")
        data = np.fromiter(itertools.chain.from_iterable(cur), dtype=np.int64).reshape(-1, 2)
    except sqlite3.Error:
        return {}
    finally:
        con.close()
    rows, cbc = data[:, 0], data[:, 1]
    ok = (rows >= 0) & (rows < len(key))
    rows, cbc = rows[ok], cbc[ok]
    k = key[rows]
    ok = k >= 0
    k, cbc = k[ok], cbc[ok]
    order = np.lexsort((cbc, k))
    k, cbc = k[order], cbc[order]
    uniq, start, count = np.unique(k, return_index=True, return_counts=True)
    return {int(g): cbc[s:s + n] for g, s, n in zip(uniq, start, count)}


def _groups_for(key: np.ndarray) -> dict[int, np.ndarray]:
    """回傳（必要時重建）各組排序後的被引數陣列。"""
    db = _db_path()
    sig = _signature(db)
    now = time.monotonic()
    fresh = (_groups.get("db") == db and
             (_groups.get("sig") == sig or now - _groups.get("built", 0.0) < REFRESH_SECONDS))
    if not fresh:
        _groups.update(db=db, sig=sig, built=now, data=_build_groups(db, key))
    return _groups["data"]


def _percentile(sorted_cbc: np.ndarray, x: int) -> float:
    lt = np.searchsorted(sorted_cbc, x, side="left")
    le = np.searchsorted(sorted_cbc, x, side="right")
    return float((lt + le) / (2 * len(sorted_cbc)))


def importance(rows) -> dict[int, dict]:
    """{row: {"cited_by_count","percentile","openalex_percentile","source"}}，每個輸入 row 都有一筆。

    沒有 OpenAlex 資料（未抓、查無、錯誤、表不存在）時各值為 None、source = "none"。
    """
    rows = _as_rows(rows)
    out = {r: {"cited_by_count": None, "percentile": None, "openalex_percentile": None,
               "source": "none"} for r in rows}
    recs = _fetch("row, status, cited_by_count, oa_percentile", rows)
    recs = {r: v for r, v in recs.items() if v[1] == "ok"}
    if not recs:
        return out
    with _lock:
        key = _group_keys()
        groups = _groups_for(key) if key is not None else {}
    for r, (_, _, cbc, oap) in recs.items():
        pct = None
        if cbc is not None and key is not None and 0 <= r < len(key) and key[r] >= 0:
            arr = groups.get(int(key[r]))
            if arr is not None and len(arr) >= MIN_POPULATION:
                pct = _percentile(arr, int(cbc))
        out[r] = {"cited_by_count": cbc, "percentile": pct,
                  "openalex_percentile": oap, "source": "openalex"}
    return out


# ---- 引用證據與覆蓋率 ----

def citation_evidence(seed_row: int, rows) -> dict[int, dict]:
    """{row: {"cites_seed","cited_by_seed"}}；每個輸入 row 都有一筆。

    cites_seed：該論文的參考文獻含種子。cited_by_seed：種子的參考文獻含該論文。
    任一方沒有 ok 的 OpenAlex 資料時為 None。OpenAlex 上 referenced_works 為空的論文
    （許多預印本沒有解析出參考文獻）無法判斷「沒有引用」，所以引用方的清單為空時也回 None。
    """
    rows = _as_rows(rows)
    seed_row = int(seed_row)
    out = {r: {"cites_seed": None, "cited_by_seed": None} for r in rows}
    recs = _fetch("row, status, openalex_id, refs_json", sorted(set(rows) | {seed_row}))
    seed = recs.get(seed_row)
    if not seed or seed[1] != "ok" or not seed[2]:
        return out
    seed_id = seed[2]
    seed_refs = set(json.loads(seed[3] or "[]"))
    for r in rows:
        rec = recs.get(r)
        if not rec or rec[1] != "ok" or not rec[2]:
            continue
        refs = json.loads(rec[3] or "[]")
        out[r] = {"cites_seed": (seed_id in refs) if refs else None,
                  "cited_by_seed": (rec[2] in seed_refs) if seed_refs else None}
    return out


def coverage(rows) -> float:
    """rows 中 status = ok（有 OpenAlex 資料）的比例；rows 為空或沒有表回 0.0。"""
    rows = _as_rows(rows)
    if not rows:
        return 0.0
    recs = _fetch("row, status", sorted(set(rows)))
    hit = sum(1 for r in rows if (rec := recs.get(r)) is not None and rec[1] == "ok")
    return hit / len(rows)

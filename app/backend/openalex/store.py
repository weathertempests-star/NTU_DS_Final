"""OpenAlex 離線表的讀取介面（後端呼叫；只讀 SQLite，不連網）。

對外函式見 docs/contracts/part-d.md：get_work、importance、citation_evidence、coverage，
以及 batch2 C3 的 label_coverage、statuses。表不存在或沒資料時一律回空值（None／0.0），不丟例外。

重要程度的 percentile 是自算的：同一個 v1 年 × 同一個 first_label、且 status = ok 的論文中，
被引數的百分位（中位排名法：(小於的篇數 + 小於等於的篇數) / (2n)，0–1，同分取平均）。
兩道保護，任一不滿足就回 None：
  - 母體（ok 且被引數不為空）至少 MIN_POPULATION 篇；
  - 該組的抓取覆蓋率 ≥ COVERAGE_MIN。覆蓋率 = 組內 status 為 ok 或 not_found 的篇數 ÷ 資料集中該組的總篇數。
    依需求補抓（live.py）只會零星補幾篇，母體會偏向「相似結果」；覆蓋率門檻讓這種組別不算百分位。
importance 中 source = openalex 的紀錄另附 group_coverage（0–1；該列沒有組別時為 None）。

快照：掃一次表，得到每列的抓取狀態、各組排序後的被引數陣列與各組覆蓋率。資料庫檔案有變動時
最多每 REFRESH_SECONDS 秒重建一次；已有快照時改在背景執行緒重建、先回舊快照（全量約 2M 筆
掃一次要數秒，不讓請求卡住）。背景爬蟲同時在寫：讀取連線設 busy timeout，WAL 模式下讀不會擋寫。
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
COVERAGE_MIN = 0.9
REFRESH_SECONDS = 30.0
BUSY_TIMEOUT_MS = 10_000
BACKGROUND_REFRESH = True   # False：過期時同步重建（測試用）

_lock = threading.Lock()
_arrays: dict = {}      # {"dir": Path, "key": 每列的組別鍵（無效為 -1）, "total": {組別鍵: 資料集中的篇數}}
_labels: dict = {}      # {"dir": Path, "index": {label: j}, "indptr", "rows"}（labels_* posting list）
_groups: dict = {}      # {"db", "sig", "built", "snap": 快照, "gen": 世代, "refreshing", "thread"}


def reset_cache() -> None:
    """清掉快取（測試或換資料目錄時用）；進行中的背景重建結果會被丟掉。"""
    with _lock:
        _arrays.clear()
        _labels.clear()
        gen = _groups.get("gen", 0) + 1
        _groups.clear()
        _groups["gen"] = gen


def _db_path() -> Path:
    return common.default_db_path()


def _connect(db: Path | None = None) -> sqlite3.Connection | None:
    """唯讀連線（busy timeout BUSY_TIMEOUT_MS）；檔案不存在或開啟失敗回 None。"""
    try:
        con = common.open_ro(db or _db_path())
    except sqlite3.Error:
        return None
    if con is not None:
        try:
            con.execute(f"PRAGMA busy_timeout={int(BUSY_TIMEOUT_MS)}")
        except sqlite3.Error:
            con.close()
            return None
    return con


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


def statuses(rows) -> dict[int, str] | None:
    """{row: status}，只含表裡有紀錄的 row。檔案或表不存在回 {}；讀取失敗（例如被鎖超過 busy timeout）回 None。"""
    rows = sorted(set(_as_rows(rows)))
    if not rows:
        return {}
    con = _connect()
    if con is None:
        return {} if not _db_path().exists() else None
    try:
        cur = con.execute("SELECT row, status FROM works WHERE row IN (SELECT value FROM json_each(?))",
                          (json.dumps(rows),))
        return {int(r): s for r, s in cur}
    except sqlite3.OperationalError as e:
        return {} if "no such table" in str(e) else None
    except sqlite3.Error:
        return None
    finally:
        con.close()


# ---- 快照：抓取狀態、各組母體與覆蓋率 ----

def _group_keys() -> np.ndarray | None:
    """每列的組別鍵 = v1 年 × 1000 + first_label；v1 缺值或無 label 為 -1。呼叫者須持有 _lock。"""
    cdir = common.cache_dir()
    if _arrays.get("dir") == cdir:
        return _arrays["key"]
    try:
        v1 = np.load(cdir / "v1_ts.npy")
        fl = np.load(cdir / "first_label.npy").astype(np.int64)
    except (OSError, ValueError):
        return None
    year = v1.astype("datetime64[s]").astype("datetime64[Y]").astype(np.int64) + 1970
    key = np.where((v1 >= 0) & (fl >= 0), year * 1000 + fl, -1)
    uniq, cnt = np.unique(key[key >= 0], return_counts=True)
    _arrays.update(dir=cdir, key=key, total=dict(zip(uniq.tolist(), cnt.tolist())))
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


def _empty_snapshot(key: np.ndarray | None) -> dict:
    return {"key": key, "n": 0, "fetched": np.zeros(0, dtype=bool), "ok": np.zeros(0, dtype=bool),
            "cbc": np.zeros(0, dtype=np.int32), "data": {}, "cov": {}}


def _build_snapshot(db: Path, key: np.ndarray | None, total: dict | None) -> dict:
    """掃一次表（status 為 ok／not_found 的列）。

    回傳 {"key", "n", "fetched": bool[n], "ok": bool[n], "cbc": int32[n]（每列被引數，未知為 -1），
    "data": {組別鍵: 排序後的被引數}, "cov": {組別鍵: 抓取覆蓋率}}；n = 資料集列數（沒有 key 時取表內最大 row + 1）。
    """
    snap = _empty_snapshot(key)
    con = _connect(db)
    if con is None:
        return snap
    try:
        # 用 fromiter 串流讀取，不先 fetchall 成 Python tuple 清單（全量時約數百 MB 的暫時記憶體）。
        # 第三欄：ok 且有被引數時為被引數，否則 -1（不進母體）。
        cur = con.execute(
            "SELECT row, status = 'ok', "
            "CASE WHEN status = 'ok' THEN COALESCE(cited_by_count, -1) ELSE -1 END "
            "FROM works WHERE status IN ('ok', 'not_found')")
        data = np.fromiter(itertools.chain.from_iterable(cur), dtype=np.int64).reshape(-1, 3)
    except (sqlite3.Error, ValueError, TypeError):
        return snap
    finally:
        con.close()
    rows, is_ok, cbc = data[:, 0], data[:, 1].astype(bool), data[:, 2]
    if key is not None:
        n = len(key)
    else:
        n = int(rows.max()) + 1 if len(rows) and 0 <= rows.max() < 100_000_000 else 0
    keep = (rows >= 0) & (rows < n)
    rows, is_ok, cbc = rows[keep], is_ok[keep], cbc[keep]
    fetched = np.zeros(n, dtype=bool)
    fetched[rows] = True
    ok = np.zeros(n, dtype=bool)
    ok[rows[is_ok]] = True
    per_row = np.full(n, -1, dtype=np.int32)
    per_row[rows] = np.minimum(cbc, np.iinfo(np.int32).max).astype(np.int32)
    snap.update(n=n, fetched=fetched, ok=ok, cbc=per_row)
    if key is None or not total:
        return snap
    k = key[rows]
    fk, fc = np.unique(k[k >= 0], return_counts=True)
    snap["cov"] = {g: c / total[g] for g, c in zip(fk.tolist(), fc.tolist()) if total.get(g)}
    m = is_ok & (cbc >= 0) & (k >= 0)
    k, c = k[m], cbc[m]
    order = np.lexsort((c, k))
    k, c = k[order], c[order]
    uniq, start, count = np.unique(k, return_index=True, return_counts=True)
    snap["data"] = {int(g): c[s:s + cnt] for g, s, cnt in zip(uniq, start, count)}
    return snap


def _refresh_in_background(db: Path, key, total, gen: int) -> None:
    sig, built = _signature(db), time.monotonic()
    try:
        snap = _build_snapshot(db, key, total)
    except Exception:           # 背景執行緒的例外不能吞掉整個快取：保留舊快照，下個週期再試
        snap = None
    with _lock:
        if _groups.get("gen", 0) != gen or _groups.get("db") != db:
            return              # reset_cache 或換資料庫之後的舊工作：丟掉
        _groups["refreshing"] = False
        _groups["built"] = built
        if snap is not None:
            _groups.update(sig=sig, snap=snap)


def _snapshot() -> dict:
    """目前的快照。第一次（或換資料目錄）同步建立；過期且檔案有變動時在背景重建，先回舊快照。"""
    db = _db_path()
    with _lock:
        key = _group_keys()
        total = _arrays.get("total") if key is not None else None
        snap = _groups.get("snap")
        now = time.monotonic()
        if snap is not None and _groups.get("db") == db and snap["key"] is key:
            if now - _groups.get("built", 0.0) < REFRESH_SECONDS or _signature(db) == _groups.get("sig"):
                return snap
            if BACKGROUND_REFRESH:
                if not _groups.get("refreshing"):
                    _groups["refreshing"] = True
                    t = threading.Thread(target=_refresh_in_background,
                                         args=(db, key, total, _groups.get("gen", 0)),
                                         name="openalex-snapshot", daemon=True)
                    _groups["thread"] = t
                    t.start()
                return snap
        sig = _signature(db)
        snap = _build_snapshot(db, key, total)
        _groups.update(db=db, sig=sig, built=now, snap=snap, refreshing=False)
        return snap


def warm() -> None:
    """還沒有快照時先建好；已有快照時不做事。live.enrich 在網路階段同時呼叫，讓第一次建快照與網路查詢重疊。"""
    with _lock:
        if _groups.get("snap") is not None and _groups.get("db") == _db_path():
            return
    try:
        _snapshot()
    except Exception:       # 預熱失敗不影響請求：之後的 importance 會照常同步建立
        pass


def citation_counts() -> np.ndarray | None:
    """每列的被引數（int32[n]，未抓到或 status 不是 ok 為 -1），與 importance 共用同一份快照。

    還沒有快照時同步建立（全量冷啟動要數秒到數十秒；後端啟動時 main.py 會在背景先建）。
    沒有資料庫、讀取失敗或完全沒有被引數時回 None。回傳的陣列不可修改。
    """
    try:
        snap = _snapshot()
    except Exception:
        return None
    c = snap.get("cbc")
    if c is None or not len(c) or not (c >= 0).any():
        return None
    return c


def _wait_refresh(timeout: float = 30.0) -> None:
    """等背景重建結束（測試用）。"""
    t = _groups.get("thread")
    if t is not None:
        t.join(timeout)


def _percentile(sorted_cbc: np.ndarray, x: int) -> float:
    lt = np.searchsorted(sorted_cbc, x, side="left")
    le = np.searchsorted(sorted_cbc, x, side="right")
    return float((lt + le) / (2 * len(sorted_cbc)))


# ---- 重要程度 ----

def importance(rows) -> dict[int, dict]:
    """{row: {"cited_by_count","percentile","openalex_percentile","source"[, "group_coverage"]}}，每個輸入 row 都有一筆。

    沒有 OpenAlex 資料（未抓、查無、錯誤、表不存在）時各值為 None、source = "none"（不含 group_coverage）。
    source = "openalex" 時另有 group_coverage：該列「v1 年 × first_label」組的抓取覆蓋率（0–1，
    四捨五入到 4 位）；沒有組別時為 None。覆蓋率 < COVERAGE_MIN 或母體 < MIN_POPULATION 時 percentile 為 None。
    """
    rows = _as_rows(rows)
    out = {r: {"cited_by_count": None, "percentile": None, "openalex_percentile": None,
               "source": "none"} for r in rows}
    recs = _fetch("row, status, cited_by_count, oa_percentile", rows)
    recs = {r: v for r, v in recs.items() if v[1] == "ok"}
    if not recs:
        return out
    snap = _snapshot()
    key = snap["key"]
    for r, (_, _, cbc, oap) in recs.items():
        pct = gcov = None
        if key is not None and 0 <= r < len(key) and key[r] >= 0:
            g = int(key[r])
            cov = snap["cov"].get(g, 0.0)
            gcov = round(cov, 4)
            arr = snap["data"].get(g)
            if (cbc is not None and cov >= COVERAGE_MIN and arr is not None
                    and len(arr) >= MIN_POPULATION):
                pct = _percentile(arr, int(cbc))
        out[r] = {"cited_by_count": cbc, "percentile": pct, "openalex_percentile": oap,
                  "source": "openalex", "group_coverage": gcov}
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


def _label_index() -> tuple | None:
    """(label → j, indptr, rows)；labels_* 讀不到回 None。呼叫者須持有 _lock。"""
    cdir = common.cache_dir()
    if _labels.get("dir") != cdir:
        try:
            vocab = json.loads((cdir / "labels_vocab.json").read_text(encoding="utf-8"))
            indptr = np.load(cdir / "labels_indptr.npy")
            lrows = np.load(cdir / "labels_rows.npy")
        except (OSError, ValueError):
            return None
        _labels.update(dir=cdir, index={lab: j for j, lab in enumerate(vocab)}, indptr=indptr, rows=lrows)
    return _labels["index"], _labels["indptr"], _labels["rows"]


def label_coverage(labels) -> dict[str, dict]:
    """{label: {"total","fetched","ok","coverage"}}；母體為 any-label（與時間軸相同的 posting list）。

    fetched = status 為 ok 或 not_found 的篇數；coverage = fetched / total（4 位小數）。
    未知類別略過。數字來自快照，最多每 REFRESH_SECONDS 秒更新一次。
    """
    with _lock:
        lab = _label_index()
    if lab is None:
        return {}
    index, indptr, lrows = lab
    snap = _snapshot()
    n = snap["n"]
    out: dict[str, dict] = {}
    for label in labels:
        j = index.get(label)
        if j is None or label in out:
            continue
        rows = np.asarray(lrows[indptr[j]:indptr[j + 1]], dtype=np.int64)
        total = int(len(rows))
        inr = rows[(rows >= 0) & (rows < n)]
        fetched = int(np.count_nonzero(snap["fetched"][inr]))
        ok = int(np.count_nonzero(snap["ok"][inr]))
        out[label] = {"total": total, "fetched": fetched, "ok": ok,
                      "coverage": round(fetched / total, 4) if total else 0.0}
    return out

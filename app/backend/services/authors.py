"""作者服務：姓名搜尋、作者簡介、論文的作者清單。索引見 data/authors.py。

同名作者以 OpenAlex 的作者 ID 區分；候選附上篇數、活躍年份與主要類別，讓使用者自己辨認。
"""
from __future__ import annotations

import numpy as np

from app.backend.data.authors import get_author_index

MAX_LIMIT = 20
TOP_LABELS = 3


def _get_store(store):
    if store is not None:
        return store
    from app.backend.data.store import get_store
    return get_store()


def _describe(store, idx, i: int) -> dict:
    from app.backend.services.timeline import ts_years
    rows = idx.rows_at(i)
    ts = store.v1_ts[rows]
    years = ts_years(ts[ts >= 0])
    lab = store.first_label[rows]
    lab = lab[lab >= 0]
    n = np.bincount(lab, minlength=1)
    top = np.lexsort((np.arange(len(n)), -n))[:TOP_LABELS]
    return {"id": f"A{int(idx.ids[i])}", "name": idx.names[i] or f"A{int(idx.ids[i])}", "count": int(len(rows)),
            "first_year": int(years.min()) if len(years) else None,
            "last_year": int(years.max()) if len(years) else None,
            "labels": [store.labels_vocab[j] for j in top if n[j] > 0]}


def describe(store, author_id: str) -> dict | None:
    """{"id","name","count","first_year","last_year","labels"}；labels 是主要類別出現最多的前三個。"""
    store = _get_store(store)
    idx = get_author_index(store)
    i = idx.position(author_id)
    return None if i is None else _describe(store, idx, i)


def search(q: str, limit: int = 8, store=None) -> list[dict]:
    store = _get_store(store)
    idx = get_author_index(store)
    return [_describe(store, idx, i) for i in idx.search(q, min(max(int(limit), 1), MAX_LIMIT))]


def of_paper(row: int, store=None) -> list[dict]:
    """論文的作者（依列名順序）：[{"id","name","count"}]。

    沒有 OpenAlex 資料時回空清單；不在索引內的作者（本資料集只有一篇）id 為 null、count 為 1。
    """
    from app.backend.openalex.store import get_work
    store = _get_store(store)
    row = int(row)
    if not 0 <= row < store.n:
        raise IndexError(f"row {row} out of range [0, {store.n})")
    work = get_work(row)
    if not work or work.get("status") != "ok":
        return []
    idx = get_author_index(store)
    out, seen = [], set()
    for a in work["authors"]:
        aid, name = a.get("id"), a.get("name")
        if not name or (aid and aid in seen):
            continue
        seen.add(aid)
        i = idx.position(aid)
        out.append({"id": aid if i is not None else None, "name": name, "count": idx.count(i) if i is not None else 1})
    return out

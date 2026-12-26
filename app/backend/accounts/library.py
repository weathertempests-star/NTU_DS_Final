"""收藏：論文、作者、類別、搜尋條件，可加筆記、分到清單。

一筆收藏以 (kind, key) 辨識，訪客（存在瀏覽器）與登入後（存在這裡）用同一種格式：
  paper     key = arXiv ID；row 只是提示。資料換過、列號變了時依 arXiv ID 重新對到正確的列
  author    key = OpenAlex 作者 ID
  category  key = 類別代碼
  search    key = JSON 陣列 [文字, 類別 | null, 起始年 | null, 結束年 | null]
標題、作者等顯示內容不由前端提供：存的時候從資料查出名稱（label），顯示時用 `resolve` 取最新內容。
"""
from __future__ import annotations

import json
import sqlite3
import unicodedata

import numpy as np

from app.backend.accounts.db import connect, now_ms
from app.backend.accounts.users import AccountError
from app.backend.data.authors import AuthorIndexMissing
from app.backend.data.store import clean_text

KINDS = ("paper", "author", "category", "search")
MAX_ITEMS, MAX_LISTS = 5000, 100
NOTE_MAX, LIST_NAME_MAX, QUERY_MAX = 2000, 40, 200
YEAR_MIN, YEAR_MAX = 1900, 2100


def _get_store(store):
    if store is not None:
        return store
    from app.backend.data.store import get_store
    return get_store()


# ---------------------------------------------------------------- 對應到資料

def paper_rows(store, wanted: list[tuple[str, int | None]]) -> list[int | None]:
    """[(arXiv ID, 列號提示)] → 列號；提示正確就不必掃描，其餘一次比對整份 ID。"""
    out: list[int | None] = []
    todo: dict[bytes, list[int]] = {}
    for i, (key, hint) in enumerate(wanted):
        b = str(key).encode("utf-8", "replace")
        if hint is not None and 0 <= int(hint) < store.n and bytes(store.arxiv_ids[int(hint)]) == b:
            out.append(int(hint))
        else:
            out.append(None)
            if b:
                todo.setdefault(b, []).append(i)
    if todo:
        width = store.arxiv_ids.dtype.itemsize
        keys = np.array([b for b in todo if len(b) <= width], dtype=store.arxiv_ids.dtype)
        for r in np.flatnonzero(np.isin(store.arxiv_ids, keys)).tolist() if len(keys) else []:
            for i in todo.pop(bytes(store.arxiv_ids[r]), []):        # 同一個 ID 有多列時取第一列
                out[i] = r
    return out


def parse_search(key: str) -> dict:
    """搜尋條件的 key → {"q","cat","from","to"}；格式不對 raise ValueError。"""
    v = json.loads(key)
    if not isinstance(v, list) or len(v) != 4:
        raise ValueError("search key must be [q, cat, from, to]")
    q, cat, a, b = v
    if not isinstance(q, str) or not (cat is None or isinstance(cat, str)):
        raise ValueError("bad search key")
    q = " ".join(q.split())
    for y in (a, b):
        if y is not None and (isinstance(y, bool) or not isinstance(y, int) or not YEAR_MIN <= y <= YEAR_MAX):
            raise ValueError("bad year")
    if not q or len(q) > QUERY_MAX or (a is not None and b is not None and a > b):
        raise ValueError("bad search key")
    return {"q": q, "cat": cat or None, "from": a, "to": b}


def _known_search(store, key: str) -> dict | None:
    """格式正確、類別也存在的搜尋條件；否則 None。"""
    try:
        s = parse_search(key)
    except ValueError:
        return None
    return s if s["cat"] is None or s["cat"] in store.label_index else None


def search_key(s: dict) -> str:
    return json.dumps([s["q"], s["cat"], s["from"], s["to"]], ensure_ascii=False, separators=(",", ":"))


def _search_label(s: dict) -> str:
    years = f"{s['from'] or ''}–{s['to'] or ''}" if s["from"] or s["to"] else ""
    return "・".join(x for x in (s["q"], s["cat"], years) if x)


def canonical(store, items: list[dict]) -> list[dict | None]:
    """[{"kind","key","row"?}] → 確認資料裡真的有，補上 row 與 label；查不到的是 None。"""
    papers = [(i, it) for i, it in enumerate(items) if it.get("kind") == "paper"]
    rows = dict(zip([i for i, _ in papers], paper_rows(store, [(it.get("key") or "", it.get("row")) for _, it in papers])))
    out: list[dict | None] = []
    for i, it in enumerate(items):
        kind, key, row, label = it.get("kind"), str(it.get("key") or ""), None, None
        if kind == "paper" and rows[i] is not None:
            row = rows[i]
            label = clean_text(store.payload(row).get("title")) or key
        elif kind == "author":
            from app.backend.services import authors
            a = authors.describe(store, key)
            label = a and a["name"]
        elif kind == "category" and key in store.label_index:
            label = key
        elif kind == "search":
            s = _known_search(store, key)
            if s:
                key, label = search_key(s), _search_label(s)
        out.append(None if label is None else {"kind": kind, "key": key, "row": row, "label": label})
    return out


def resolve(items: list[dict], store=None) -> list[dict | None]:
    """顯示用的內容，順序同輸入；資料裡沒有（或作者索引未建立）的是 None。

    paper → Paper（不含摘要）；author → 作者簡介；category → {"label","count"}；search → {"q","cat","from","to"}。
    """
    store = _get_store(store)
    idx = [i for i, it in enumerate(items) if it.get("kind") == "paper"]
    rows = paper_rows(store, [(items[i].get("key") or "", items[i].get("row")) for i in idx])
    found = [(i, r) for i, r in zip(idx, rows) if r is not None]
    papers = dict(zip([i for i, _ in found], store.papers([r for _, r in found], abstract=False)))
    out: list[dict | None] = []
    for i, it in enumerate(items):
        kind, key, data = it.get("kind"), str(it.get("key") or ""), None
        if kind == "paper":
            data = papers.get(i)
        elif kind == "author":
            from app.backend.services import authors
            try:
                data = authors.describe(store, key)
            except AuthorIndexMissing:
                data = None
        elif kind == "category" and key in store.label_index:
            data = {"label": key, "count": store.label_count(key)}
        elif kind == "search":
            data = _known_search(store, key)
        out.append(data)
    return out


# ---------------------------------------------------------------- 讀取

def _lists(conn, user_id: int) -> list[dict]:
    return [{"id": r["id"], "name": r["name"], "created_at": r["created_at"]} for r in conn.execute(
        "SELECT id, name, created_at FROM lists WHERE user_id = ? ORDER BY name_key", (user_id,))]


def _items(conn, user_id: int, item_id: int | None = None) -> list[dict]:
    member: dict[int, list[int]] = {}
    for r in conn.execute("SELECT li.item_id, li.list_id FROM list_items li JOIN items i ON i.id = li.item_id "
                          "WHERE i.user_id = ? AND (? IS NULL OR i.id = ?) ORDER BY li.list_id", (user_id, item_id, item_id)):
        member.setdefault(r["item_id"], []).append(r["list_id"])
    return [{"kind": r["kind"], "key": r["key"], "row": r["row"], "label": r["label"], "note": r["note"],
             "saved_at": r["saved_at"], "lists": member.get(r["id"], [])} for r in conn.execute(
        "SELECT * FROM items WHERE user_id = ? AND (? IS NULL OR id = ?) ORDER BY saved_at DESC, id DESC", (user_id, item_id, item_id))]


def load(user_id: int) -> dict:
    """{"items": [...], "lists": [...]}；只讀 SQLite，不碰論文資料，所以每頁都能先載入收藏狀態。"""
    with connect() as conn:
        return {"items": _items(conn, user_id), "lists": _lists(conn, user_id)}


# ---------------------------------------------------------------- 收藏

def _note(value) -> str:
    v = str(value or "").strip()
    if len(v) > NOTE_MAX:
        raise AccountError(422, "note_too_long", f"筆記最多 {NOTE_MAX} 個字。", "note")
    return v


def _own_lists(conn, user_id: int, ids) -> list[int]:
    ids = sorted({int(i) for i in ids})
    have = {r["id"] for r in conn.execute("SELECT id FROM lists WHERE user_id = ?", (user_id,))}
    if any(i not in have for i in ids):
        raise AccountError(404, "unknown_list", "找不到這個清單，可能已在別的裝置刪除。")
    return ids


def _set_lists(conn, item_id: int, ids) -> None:
    conn.execute("DELETE FROM list_items WHERE item_id = ?", (item_id,))
    conn.executemany("INSERT OR IGNORE INTO list_items (list_id, item_id) VALUES (?, ?)", [(i, item_id) for i in ids])


def _room(conn, user_id: int) -> int:
    return MAX_ITEMS - conn.execute("SELECT COUNT(*) FROM items WHERE user_id = ?", (user_id,)).fetchone()[0]


def _when(value, now: int) -> int:
    return min(max(int(value), 0), now) if value is not None else now


def put(user_id: int, kind: str, key: str, row: int | None = None, note: str | None = None, lists: list[int] | None = None,
        saved_at: int | None = None, create: bool = True, store=None) -> dict:
    """新增或更新一筆收藏；note、lists 沒給就維持原值。saved_at 用於復原剛取消的收藏。

    create=False：只更新已收藏的，不在時 409（改筆記用：別的裝置剛取消收藏的話，不該悄悄加回來）。
    """
    note = None if note is None else _note(note)
    with connect() as conn:                          # 已收藏的只改筆記或清單，不必再查論文資料
        known = conn.execute("SELECT 1 FROM items WHERE user_id = ? AND kind = ? AND key = ?", (user_id, kind, key)).fetchone()
    if known or not create:
        item = {"kind": kind, "key": key, "row": row, "label": None}
    else:
        item = canonical(_get_store(store), [{"kind": kind, "key": key, "row": row}])[0]
        if item is None:
            raise AccountError(404, "unknown_item", "資料裡沒有這一筆，無法收藏。")
    with connect(write=True) as conn:
        got = conn.execute("SELECT id FROM items WHERE user_id = ? AND kind = ? AND key = ?", (user_id, kind, item["key"])).fetchone()
        ids = None if lists is None else _own_lists(conn, user_id, lists)
        if got:
            iid = got["id"]
            if note is not None:
                conn.execute("UPDATE items SET note = ? WHERE id = ?", (note, iid))
        else:
            if item["label"] is None:                # 只更新，或剛才還在、這時已被另一個請求取消收藏
                raise AccountError(409, "item_removed", "這筆收藏已在別的分頁或裝置取消，剛才的修改沒有存入。")
            if _room(conn, user_id) <= 0:
                raise AccountError(409, "library_full", f"收藏最多 {MAX_ITEMS:,} 筆，請先移除一些。")
            iid = conn.execute("INSERT INTO items (user_id, kind, key, row, label, note, saved_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                               (user_id, kind, item["key"], item["row"], item["label"], note or "", _when(saved_at, now_ms()))).lastrowid
        if ids is not None:
            _set_lists(conn, iid, ids)
        return _items(conn, user_id, iid)[0]


def remove(user_id: int, items: list[tuple[str, str]]) -> int:
    with connect(write=True) as conn:
        return sum(conn.execute("DELETE FROM items WHERE user_id = ? AND kind = ? AND key = ?", (user_id, k, key)).rowcount
                   for k, key in items)


# ---------------------------------------------------------------- 清單

def _list_name(value) -> str:
    v = " ".join("".join(c if unicodedata.category(c)[0] != "C" else " " for c in str(value or "")).split())
    if not v or len(v) > LIST_NAME_MAX:
        raise AccountError(422, "bad_list_name", f"清單名稱要 1–{LIST_NAME_MAX} 個字。", "name")
    return v


def _add_list(conn, user_id: int, name: str) -> int:
    if conn.execute("SELECT COUNT(*) FROM lists WHERE user_id = ?", (user_id,)).fetchone()[0] >= MAX_LISTS:
        raise AccountError(409, "too_many_lists", f"清單最多 {MAX_LISTS} 個。", "name")
    try:
        return conn.execute("INSERT INTO lists (user_id, name, name_key, created_at) VALUES (?, ?, ?, ?)",
                            (user_id, name, name.casefold(), now_ms())).lastrowid
    except sqlite3.IntegrityError:
        raise AccountError(409, "list_exists", f"已經有「{name}」這個清單。", "name") from None


def create_list(user_id: int, name: str) -> dict:
    name = _list_name(name)
    with connect(write=True) as conn:
        lid = _add_list(conn, user_id, name)
        return next(x for x in _lists(conn, user_id) if x["id"] == lid)


def rename_list(user_id: int, list_id: int, name: str) -> dict:
    name = _list_name(name)
    with connect(write=True) as conn:
        _own_lists(conn, user_id, [list_id])
        try:
            conn.execute("UPDATE lists SET name = ?, name_key = ? WHERE id = ?", (name, name.casefold(), list_id))
        except sqlite3.IntegrityError:
            raise AccountError(409, "list_exists", f"已經有「{name}」這個清單。", "name") from None
        return next(x for x in _lists(conn, user_id) if x["id"] == list_id)


def delete_list(user_id: int, list_id: int) -> None:
    """只刪清單，裡面的收藏留著。"""
    with connect(write=True) as conn:
        _own_lists(conn, user_id, [list_id])
        conn.execute("DELETE FROM lists WHERE id = ?", (list_id,))


def assign(user_id: int, list_id: int, items: list[tuple[str, str]], add: bool) -> int:
    """把多筆收藏加入（或移出）清單，回傳有變動的筆數；沒有收藏的項目略過。"""
    with connect(write=True) as conn:
        _own_lists(conn, user_id, [list_id])
        sql = ("INSERT OR IGNORE INTO list_items (list_id, item_id) SELECT ?, id FROM items WHERE user_id = ? AND kind = ? AND key = ?" if add else
               "DELETE FROM list_items WHERE list_id = ? AND item_id IN (SELECT id FROM items WHERE user_id = ? AND kind = ? AND key = ?)")
        return sum(conn.execute(sql, (list_id, user_id, k, key)).rowcount for k, key in items)


# ---------------------------------------------------------------- 併入訪客收藏、匯入檔案

def merge(user_id: int, items: list[dict], lists: list[str], store=None) -> dict:
    """併入另一份收藏：items 的 lists 是清單「名稱」。

    已收藏的不重複新增：帳號裡沒有筆記時才用匯入的筆記，清單取聯集。資料裡查不到的項目略過並計數。
    回傳 {"added", "updated", "skipped"}。
    """
    now = now_ms()
    notes = [_note(it.get("note")) for it in items]
    names = {n.casefold(): n for n in (_list_name(x) for x in [*lists, *(x for it in items for x in it.get("lists") or [])])}
    try:
        found = canonical(_get_store(store), items)
    except AuthorIndexMissing:                       # 沒有作者索引時，作者項目略過，其餘照常
        rest = canonical(_get_store(store), [it for it in items if it.get("kind") != "author"])
        found = [None if it.get("kind") == "author" else rest.pop(0) for it in items]
    added = updated = 0
    with connect(write=True) as conn:
        ids = {r["name_key"]: r["id"] for r in conn.execute("SELECT id, name_key FROM lists WHERE user_id = ?", (user_id,))}
        for k, n in names.items():
            if k not in ids:
                ids[k] = _add_list(conn, user_id, n)
        room = _room(conn, user_id)
        for it, item, note in zip(items, found, notes):
            if item is None:
                continue
            got = conn.execute("SELECT id, note FROM items WHERE user_id = ? AND kind = ? AND key = ?",
                               (user_id, item["kind"], item["key"])).fetchone()
            changed = False
            if got:
                iid = got["id"]
                if note and not got["note"]:
                    conn.execute("UPDATE items SET note = ? WHERE id = ?", (note, iid))
                    changed = True
            else:
                if room <= 0:
                    raise AccountError(409, "library_full", f"收藏最多 {MAX_ITEMS:,} 筆，請先移除一些。")
                room -= 1
                added += 1
                iid = conn.execute("INSERT INTO items (user_id, kind, key, row, label, note, saved_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                   (user_id, item["kind"], item["key"], item["row"], item["label"], note, _when(it.get("saved_at"), now))).lastrowid
            for n in it.get("lists") or []:
                changed |= bool(conn.execute("INSERT OR IGNORE INTO list_items (list_id, item_id) VALUES (?, ?)",
                                             (ids[_list_name(n).casefold()], iid)).rowcount)
            updated += bool(got and changed)
    return {"added": added, "updated": updated, "skipped": sum(x is None for x in found)}

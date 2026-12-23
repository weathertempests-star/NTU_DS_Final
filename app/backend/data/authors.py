"""作者索引：OpenAlex 作者 ID ↔ 論文 row，以及作者姓名搜尋。

由 `python -m app.backend.scripts.build_author_index` 從 OpenAlex SQLite（works.authors_json）建立，
存在 `<DATA_CACHE_DIR>/authors/`。只收至少 MIN_PAPERS 篇的作者；作者依篇數由多到少編號，
所以姓名搜尋的 posting 由小到大就是排名順序。

檔案：
  authors.npz   ids（int64，作者 ID 去掉開頭的 A）、indptr、rows（每位作者的 row 遞增）、
                tok_indptr、tok_authors（姓名詞 → 作者編號，遞增）
  names.txt     每行一位作者的姓名（順序同 ids）
  tokens.txt    每行一個姓名詞（依位元組排序）
  meta.json     {"version", "n_rows", "authors", "min_papers"}
"""
from __future__ import annotations

import json
import re
import threading
import unicodedata
from bisect import bisect_left
from pathlib import Path

import numpy as np

INDEX_VERSION = 1
MIN_PAPERS = 2
_ID = re.compile(r"^A(\d{1,18})$")
_TOK = re.compile(r"[^\W_]+")
# NFKD 拆不開的字母（Łukasz、Øystein…）
_LETTERS = str.maketrans({"ł": "l", "ø": "o", "đ": "d", "ß": "ss", "æ": "ae", "œ": "oe", "ı": "i", "þ": "th", "ð": "d"})


class AuthorIndexMissing(RuntimeError):
    """作者索引尚未建立。"""


def name_tokens(name: str) -> list[str]:
    """姓名 → 小寫、去重音的詞（去重、保留順序）。"""
    s = "".join(c for c in unicodedata.normalize("NFKD", str(name or "").lower()) if not unicodedata.combining(c))
    return list(dict.fromkeys(_TOK.findall(s.translate(_LETTERS))))


def parse_id(author_id) -> int | None:
    m = _ID.match(str(author_id or ""))
    return int(m.group(1)) if m else None


def build_arrays(pairs, names: dict[int, str], min_papers: int = MIN_PAPERS) -> dict:
    """(作者 ID, row) 的整數陣列 (M, 2) 與 {ID: 姓名} → 索引內容（供 save 與測試使用）。"""
    pairs = np.unique(np.asarray(pairs, dtype=np.int64).reshape(-1, 2), axis=0)     # 同一篇重複列名只算一次
    aid, start, cnt = np.unique(pairs[:, 0], return_index=True, return_counts=True)
    keep = np.flatnonzero(cnt >= min_papers)
    keep = keep[np.lexsort((aid[keep], -cnt[keep]))]                                # 篇數多的在前，同篇數依 ID
    ids, counts = aid[keep], cnt[keep]
    indptr = np.concatenate([[0], np.cumsum(counts)]).astype(np.int64)
    take = np.repeat(start[keep] - indptr[:-1], counts) + np.arange(indptr[-1])
    rows = pairs[take, 1].astype(np.int32)
    nm = [" ".join(str(names.get(int(a)) or "").split()) for a in ids]
    post: dict[str, list[int]] = {}
    for i, n in enumerate(nm):
        for t in name_tokens(n):
            post.setdefault(t, []).append(i)
    toks = sorted(post)
    tok_indptr = np.concatenate([[0], np.cumsum([len(post[t]) for t in toks])]).astype(np.int64)
    tok_authors = np.fromiter((i for t in toks for i in post[t]), dtype=np.int32, count=int(tok_indptr[-1]))
    return dict(ids=ids, indptr=indptr, rows=rows, names=nm, tokens=toks,
                tok_indptr=tok_indptr, tok_authors=tok_authors)


def save(folder: Path, a: dict, n_rows: int, min_papers: int = MIN_PAPERS) -> None:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    np.savez(folder / "authors.npz", **{k: a[k] for k in ("ids", "indptr", "rows", "tok_indptr", "tok_authors")})
    (folder / "names.txt").write_bytes("\n".join(a["names"]).encode("utf-8"))
    (folder / "tokens.txt").write_bytes("\n".join(a["tokens"]).encode("utf-8"))
    (folder / "meta.json").write_text(json.dumps({"version": INDEX_VERSION, "n_rows": int(n_rows),
                                                  "authors": len(a["ids"]), "min_papers": min_papers}),
                                      encoding="utf-8")


class AuthorIndex:
    def __init__(self, a: dict):
        self.ids, self.indptr, self.rows = a["ids"], a["indptr"], a["rows"]
        self.names, self.tokens = a["names"], a["tokens"]
        self.tok_indptr, self.tok_authors = a["tok_indptr"], a["tok_authors"]
        self._by_id = np.argsort(self.ids, kind="stable")
        self._sorted_ids = self.ids[self._by_id]

    @classmethod
    def load(cls, folder: Path, n_rows: int) -> "AuthorIndex":
        folder = Path(folder)
        try:
            meta = json.loads((folder / "meta.json").read_text(encoding="utf-8"))
            if meta.get("version") != INDEX_VERSION or meta.get("n_rows") != n_rows:
                raise AuthorIndexMissing("author index does not match the data; rebuild it")
            with np.load(folder / "authors.npz") as z:
                a = {k: z[k] for k in z.files}
            for key in ("names", "tokens"):
                raw = (folder / f"{key}.txt").read_bytes().decode("utf-8")
                a[key] = raw.split("\n") if raw else []
        except (OSError, ValueError, KeyError) as e:
            raise AuthorIndexMissing(f"author index not available: {e}") from e
        return cls(a)

    def __len__(self) -> int:
        return len(self.ids)

    def position(self, author_id: str) -> int | None:
        v = parse_id(author_id)
        if v is None:
            return None
        i = int(np.searchsorted(self._sorted_ids, v))
        return int(self._by_id[i]) if i < len(self._sorted_ids) and self._sorted_ids[i] == v else None

    def count(self, i: int) -> int:
        return int(self.indptr[i + 1] - self.indptr[i])

    def rows_at(self, i: int) -> np.ndarray:
        return self.rows[self.indptr[i]:self.indptr[i + 1]]

    def rows_of(self, author_id: str) -> np.ndarray:
        """作者的 posting list（int32、遞增）；未知作者回空陣列。"""
        i = self.position(author_id)
        return np.empty(0, dtype=np.int32) if i is None else self.rows_at(i)

    def _prefix(self, tok: str) -> np.ndarray:
        lo = bisect_left(self.tokens, tok)
        hi = bisect_left(self.tokens, tok + "\U0010ffff")
        part = self.tok_authors[self.tok_indptr[lo]:self.tok_indptr[hi]]
        return part if hi - lo <= 1 else np.unique(part)

    def search(self, text: str, limit: int = 8) -> list[int]:
        """每個輸入詞都要是姓名中某個詞的前綴；整個詞完全相同者優先，其次依篇數。"""
        toks = name_tokens(text)
        if not toks or max(map(len, toks)) < 2:              # 只打一個字母時候選沒有意義
            return []
        lists = sorted((self._prefix(t) for t in toks), key=len)
        got = lists[0]
        for other in lists[1:]:
            if not len(got):
                return []
            got = got[np.isin(got, other, assume_unique=True)]
        head = got[:max(limit * 20, 200)].tolist()           # 已依篇數排好，只在前段調整完全相符的順序
        want = set(toks)
        head.sort(key=lambda i: (-len(want & set(name_tokens(self.names[i]))), i))
        return head[:limit]


_CACHE: dict[tuple, AuthorIndex] = {}
_LOCK = threading.Lock()


def get_author_index(store) -> AuthorIndex:
    """store 的作者索引（行程內快取）；沒有索引時 raise AuthorIndexMissing。"""
    injected = getattr(store, "author_index", None)
    if injected is not None:
        return injected
    folder = Path(store.cache_dir) / "authors"
    key = (str(folder), int(store.n))
    with _LOCK:
        if key not in _CACHE:
            _CACHE[key] = AuthorIndex.load(folder, int(store.n))
        return _CACHE[key]


def reset_cache() -> None:
    with _LOCK:
        _CACHE.clear()

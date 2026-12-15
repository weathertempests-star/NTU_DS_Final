"""標題詞索引（lexical）：模糊文字查詢的第一段，產生候選與查詢向量的錨點。

索引（`build_title_index` 產生，放在 `<DATA_CACHE_DIR>/search/`）：
- `title_vocab.json`：排序過的詞表；`title_indptr.npy`（int64）＋ `title_rows.npy`（int32）是
  詞 → 遞增 row ids 的 CSR posting list（與 labels 相同格式）。
- `title_len.npy`（uint8）：每篇標題的相異詞數，BM25 長度正規化用。
- `title_tri_indptr.npy` ＋ `title_tri_words.npy`：字元 trigram → 詞 id 的 CSR，模糊比對用。
  trigram 取自 `$詞$`，字元只有 `$a-z0-9`（37 個），所以 trigram 直接編成 0–50652 的整數。

斷詞：`terms.clean_title`（去 LaTeX、重音、轉小寫）→ 英數字片段（連字號拆開）→ 去英文虛詞
→ 輕量的複數還原（networks → network），建索引與查詢用同一套。

查詢（`TitleIndex.search`）：
1. 每個查詢詞展開成變體：本身（在詞表中）＋ 拼錯容錯（字元 trigram 召回候選，再用 Damerau–Levenshtein
   確認距離 ≤ 1（4–7 字）或 ≤ 2（8 字以上））＋ 最後一個詞的前綴補全（打字中的 "transf" → transformer）。
   詞本身已夠常見（df ≥ RARE_DF）就不做容錯；罕見詞只接受常見得多的變體（見 `expand`）。
2. 變體的權重 = 相似度 × 代表詞的 IDF（使用者指的是同一個詞，所以一個查詢詞只用一個 IDF，
   罕見的拼錯變體不會因為 IDF 高而排到前面）；同一個查詢詞的多個變體對同一篇只取最大權重，不同查詢詞相加。
3. BM25 的長度正規化（tf 在標題中幾乎都是 1，所以只剩長度項）。
4. 可帶 filter 的 eligible rows（遞增陣列）：posting 先與它求交集，結果一定符合 filter。
"""
from __future__ import annotations

import bisect
import json
import math
import re
import threading
import time
from array import array
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from app.backend.engine.filters import _member
from app.backend.services.terms import clean_title

INDEX_VERSION = 1
_TOKEN = re.compile(r"[a-z0-9]+")
STOP = frozenset("""
a an and are as at be by for from in into is it its of on or that the this to via with we our using
""".split())

ALPHA = "$abcdefghijklmnopqrstuvwxyz0123456789"
_CODE = {c: i for i, c in enumerate(ALPHA)}
N_TRI = len(ALPHA) ** 3

RARE_DF = 20             # df 低於此值的查詢詞才做拼錯容錯
MAX_VARIANTS = 5         # 每個查詢詞最多幾個模糊變體
FUZZY_CANDIDATES = 300   # trigram 召回後最多驗證幾個候選的編輯距離
DOMINANT = 50            # 罕見詞只接受 df ≥ 原詞 df × 此值的變體
NOISE_RATIO = 0.01       # 模糊變體的 df 至少要是最佳變體的 1%
SIM_BY_DIST = {0: 1.0, 1: 0.85, 2: 0.7}
PREFIX_SIM = 0.8
BM25_K1, BM25_B = 1.2, 0.75


class SearchIndexMissing(RuntimeError):
    """標題索引檔不存在或與資料筆數不符；API 轉成 503 search_index_missing。"""


# ---------------------------------------------------------------- 斷詞

def stem(tok: str) -> str:
    """輕量複數還原：networks → network、studies → study；-ss／-us／-is 結尾不動。"""
    if len(tok) > 4 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith(("ss", "us", "is")):
        return tok[:-1]
    return tok


def tokenize(text) -> list[str]:
    """標題或查詢 → 詞（依出現順序、可重複）。"""
    out = []
    for t in _TOKEN.findall(clean_title(text or "")):
        if t in STOP or (len(t) < 2 and not t.isdigit()):
            continue
        out.append(stem(t))
    return out


def trigrams(word: str) -> np.ndarray:
    """`$word$` 的字元 trigram 編碼（int32，可重複）。"""
    s = f"${word}$"
    return np.array([(_CODE[s[i]] * 37 + _CODE[s[i + 1]]) * 37 + _CODE[s[i + 2]]
                     for i in range(len(s) - 2)], dtype=np.int32)


def edit_distance(a: str, b: str, limit: int) -> int:
    """Damerau–Levenshtein（相鄰對調算 1 次，OSA 版本）；超過 limit 時提早回 limit + 1。"""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    prev2 = None
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            v = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                v = min(v, prev2[j - 2] + 1)
            cur[j] = v
            best = min(best, v)
        if best > limit:
            return limit + 1
        prev2, prev = prev, cur
    return prev[-1]


# ---------------------------------------------------------------- 建索引

def _iter_titles(store, limit: int | None):
    """依 row 順序讀 payloads.jsonl 的標題（第 i 行 = row i）。"""
    n = store.n if limit is None else min(int(limit), store.n)
    with open(store._payload_path, "rb") as f:
        for row in range(n):
            line = f.readline()
            if not line:
                raise ValueError(f"payloads.jsonl 只有 {row} 行，少於 {n}")
            yield row, json.loads(line).get("title")


def build_title_index(store, out_dir: Path | str, limit: int | None = None, log=print) -> dict:
    """掃一次全部標題，寫出索引檔；回傳 meta。全量約 1–3 分鐘（主要是 JSON 解析）。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    n = store.n if limit is None else min(int(limit), store.n)
    vocab: dict[str, int] = {}
    tids, rows = array("i"), array("i")
    lens = np.zeros(n, dtype=np.uint8)
    for row, title in _iter_titles(store, limit):
        toks = set(tokenize(title))
        lens[row] = min(len(toks), 255)
        for t in toks:
            tid = vocab.get(t)
            if tid is None:
                tid = vocab[t] = len(vocab)
            tids.append(tid)
            rows.append(row)
        if log and row and row % 500_000 == 0:
            log(f"  {row:,} titles  {time.perf_counter() - t0:.0f}s")

    words = sorted(vocab)
    remap = np.empty(len(words), dtype=np.int32)
    for new, w in enumerate(words):
        remap[vocab[w]] = new
    tid_arr = remap[np.frombuffer(tids, dtype=np.int32)]
    row_arr = np.frombuffer(rows, dtype=np.int32)
    order = np.argsort(tid_arr, kind="stable")             # 穩定排序：同一詞內 row 維持遞增
    counts = np.bincount(tid_arr, minlength=len(words))
    indptr = np.zeros(len(words) + 1, dtype=np.int64)
    np.cumsum(counts, out=indptr[1:])

    tri_word, tri_code = array("i"), array("i")
    for i, w in enumerate(words):
        for c in np.unique(trigrams(w)):
            tri_code.append(int(c))
            tri_word.append(i)
    tc = np.frombuffer(tri_code, dtype=np.int32)
    tw = np.frombuffer(tri_word, dtype=np.int32)
    o = np.argsort(tc, kind="stable")
    tri_indptr = np.zeros(N_TRI + 1, dtype=np.int64)
    np.cumsum(np.bincount(tc, minlength=N_TRI), out=tri_indptr[1:])

    (out / "title_vocab.json").write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")
    np.save(out / "title_indptr.npy", indptr)
    np.save(out / "title_rows.npy", row_arr[order])
    np.save(out / "title_len.npy", lens)
    np.save(out / "title_tri_indptr.npy", tri_indptr)
    np.save(out / "title_tri_words.npy", tw[o])
    meta = {"version": INDEX_VERSION, "n": n, "vocab": len(words), "postings": int(len(row_arr)),
            "build_s": round(time.perf_counter() - t0, 1)}
    (out / "title_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    if log:
        log(f"  title index: {meta}")
    return meta


# ---------------------------------------------------------------- 查詢

@dataclass
class TermMatch:
    token: str                                   # 斷詞後的查詢詞
    variants: list[tuple[str, float, int]]      # (詞, 相似度, df)，依權重排序
    correction: str | None = None               # 回報給使用者的更正（例如 trasformer → transformer）
    prefix: bool = False                        # 是否用了前綴補全
    head: str | None = None                     # 代表詞（更正後的詞／原詞／最常見的補全），IDF 用它的


@dataclass
class LexicalResult:
    rows: np.ndarray                             # int64，依分數降冪（同分 row 小者在前）
    scores: np.ndarray                           # float32
    terms: list[TermMatch] = field(default_factory=list)
    matched: int = 0                             # 至少命中一個詞（且符合 filter）的篇數


class TitleIndex:
    def __init__(self, index_dir: Path | str, n_expected: int | None = None):
        d = Path(index_dir)
        meta_path = d / "title_meta.json"
        if not meta_path.exists():
            raise SearchIndexMissing(f"title index not found in {d}; run "
                                     "`python -m app.backend.scripts.build_title_index`")
        self.meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if self.meta.get("version") != INDEX_VERSION:
            raise SearchIndexMissing(f"title index version {self.meta.get('version')} != {INDEX_VERSION}; rebuild it")
        if n_expected is not None and self.meta["n"] != n_expected:
            raise SearchIndexMissing(f"title index covers {self.meta['n']} rows but data has {n_expected}; rebuild it")
        self.words: list[str] = json.loads((d / "title_vocab.json").read_text(encoding="utf-8"))
        self.indptr = np.load(d / "title_indptr.npy")
        self.rows = np.load(d / "title_rows.npy")
        self.lens = np.load(d / "title_len.npy")
        self.tri_indptr = np.load(d / "title_tri_indptr.npy")
        self.tri_words = np.load(d / "title_tri_words.npy")
        self.n = int(self.meta["n"])
        self.df = np.diff(self.indptr).astype(np.int64)
        self.word_len = np.fromiter((len(w) for w in self.words), dtype=np.int16, count=len(self.words))
        self.avg_len = float(self.lens.mean()) if self.n else 1.0

    # ---- 詞表 ----
    def word_id(self, w: str) -> int | None:
        i = bisect.bisect_left(self.words, w)
        return i if i < len(self.words) and self.words[i] == w else None

    def postings(self, wid: int) -> np.ndarray:
        return self.rows[self.indptr[wid]:self.indptr[wid + 1]]

    def idf(self, wid: int) -> float:
        df = int(self.df[wid])
        return math.log(1 + (self.n - df + 0.5) / (df + 0.5))

    # ---- 模糊展開 ----
    def fuzzy(self, tok: str, max_edits: int) -> list[tuple[int, int]]:
        """編輯距離 ≤ max_edits 的詞（不含 tok 本身）：[(詞 id, 距離)]。"""
        tri = np.unique(trigrams(tok))
        parts = [self.tri_words[self.tri_indptr[c]:self.tri_indptr[c + 1]] for c in tri]
        if not parts:
            return []
        cand, cnt = np.unique(np.concatenate(parts), return_counts=True)
        need = max(1, len(tri) - 4 * max_edits)                # 一次編輯（含相鄰對調）最多破壞 4 個 trigram
        ok = (cnt >= need) & (np.abs(self.word_len[cand] - len(tok)) <= max_edits)
        cand, cnt = cand[ok], cnt[ok]
        if len(cand) > FUZZY_CANDIDATES:
            keep = np.argsort(-cnt, kind="stable")[:FUZZY_CANDIDATES]
            cand = cand[keep]
        out = []
        for wid in cand.tolist():
            w = self.words[wid]
            if w == tok:
                continue
            d = edit_distance(tok, w, max_edits)
            if d <= max_edits:
                out.append((wid, d))
        return out

    def prefix(self, tok: str, top: int = MAX_VARIANTS) -> list[int]:
        """以 tok 開頭（且比 tok 長）的詞中 df 最高的幾個。"""
        lo = bisect.bisect_left(self.words, tok)
        hi = bisect.bisect_left(self.words, tok + "{")        # '{' 排在 z 之後
        if hi - lo <= 0:
            return []
        ids = np.arange(lo, hi)
        ids = ids[self.word_len[ids] > len(tok)]
        return ids[np.argsort(-self.df[ids], kind="stable")[:top]].tolist()   # df 降冪

    def expand(self, tok: str, allow_prefix: bool = False) -> TermMatch:
        """查詢詞 → 變體。

        - 詞表沒有這個詞：編輯距離內的詞都當變體，最佳者回報為更正。
        - 有但很罕見（df < RARE_DF）：只收 df ≥ DOMINANT × df 的變體（例如 df 2 的拼錯 "trasformer"
          旁邊有 df 上萬的 "transformer"），避免把正確的罕見詞（"generative"）改成常見詞（"generation"）。
        - 候選排序 = log(1 + df) − 2 × 距離：距離 1 的詞優先於距離 2 的更常見詞。
        """
        wid = self.word_id(tok)
        df = int(self.df[wid]) if wid is not None else 0
        var: dict[int, float] = {}
        if wid is not None:
            var[wid] = 1.0
        corr = None
        used_prefix = False
        pre = self.prefix(tok) if allow_prefix and len(tok) >= 3 and (wid is None or df < RARE_DF) else []
        if df < RARE_DF and len(tok) >= 4 and not tok.isdigit():
            fz = self.fuzzy(tok, 1 if len(tok) <= 7 else 2)
            min_df = DOMINANT * df if df else 1
            fz = [(w, d) for w, d in fz if self.df[w] >= min_df]
            fz.sort(key=lambda x: (-(math.log1p(self.df[x[0]]) - 2.0 * x[1]), x[0]))
            if fz:
                best, bd = fz[0]
                floor = self.df[best] * NOISE_RATIO              # 太罕見的變體（多半也是拼錯）不收
                fz = [(w, d) for w, d in fz if self.df[w] >= floor]
            # 打字中的最後一個詞：前綴補全比拼錯更正更可能（"netw" → network，而不是 net）
            if fz and not (pre and self.df[pre[0]] >= self.df[fz[0][0]]):
                for w, d in fz[:MAX_VARIANTS]:
                    var[w] = max(var.get(w, 0.0), SIM_BY_DIST[d])
                best, bd = fz[0]
                corr = self.words[best]
                var[best] = 1.0                                # 「你要找的是…」：更正後的詞給滿分
                if wid is not None:
                    var[wid] = SIM_BY_DIST[bd]
        for w in pre:
            if w not in var:
                var[w] = PREFIX_SIM
                used_prefix = True
        items = sorted(var.items(), key=lambda x: (-x[1], -self.df[x[0]]))
        head = corr or (tok if wid is not None else (self.words[pre[0]] if pre else None))
        return TermMatch(tok, [(self.words[w], s, int(self.df[w])) for w, s in items], corr, used_prefix, head)

    def analyze(self, text: str) -> list[TermMatch]:
        toks = list(dict.fromkeys(tokenize(text)))            # 去重、保留順序
        ends_mid_word = bool(text) and text[-1:].isalnum()    # 最後一個詞可能還沒打完
        return [self.expand(t, allow_prefix=ends_mid_word and i == len(toks) - 1) for i, t in enumerate(toks)]

    # ---- 搜尋 ----
    def search(self, text: str, elig: np.ndarray | None = None, top: int = 200,
               terms: list[TermMatch] | None = None, prior: np.ndarray | None = None,
               prior_w: float = 0.0) -> LexicalResult:
        """BM25 風格的標題搜尋；elig（遞增 row ids）給定時只回傳其中的列。

        prior（每列 0–1 的先驗，例如被引數）給定時，分數乘上 (1 + prior_w · prior)。
        BM25 只看詞與標題長度，單一常見詞（如 attention）會有上千篇同分；先驗讓同分或接近同分的
        標題依重要程度排序，又不會蓋過「多對中一個查詢詞」的差距。
        """
        terms = self.analyze(text) if terms is None else terms
        all_r, all_w = [], []
        for tm in terms:
            if not tm.variants:
                continue
            hid = self.word_id(tm.head) if tm.head else None
            idf = self.idf(hid) if hid is not None else self.idf(self.word_id(tm.variants[0][0]))
            rs, ws = [], []
            for w, sim, _df in tm.variants:                   # variants 已依相似度降冪
                p = self.postings(self.word_id(w))
                if elig is not None:
                    p = p[_member(elig, p)]
                if len(p):
                    rs.append(p)
                    ws.append(np.full(len(p), sim * idf, dtype=np.float32))
            if not rs:
                continue
            r = np.concatenate(rs)
            wv = np.concatenate(ws)
            o = np.argsort(-wv, kind="stable")                # 同一查詢詞：每篇只取最大權重的變體
            r, wv = r[o], wv[o]
            u, first = np.unique(r, return_index=True)
            all_r.append(u)
            all_w.append(wv[first])
        if not all_r:
            return LexicalResult(np.empty(0, np.int64), np.empty(0, np.float32), terms, 0)
        u, inv = np.unique(np.concatenate(all_r), return_inverse=True)
        s = np.bincount(inv, weights=np.concatenate(all_w)).astype(np.float32)
        ln = self.lens[u].astype(np.float32)
        s *= (BM25_K1 + 1) / (1 + BM25_K1 * (1 - BM25_B + BM25_B * ln / self.avg_len))
        if prior is not None and prior_w:
            s *= 1 + prior_w * prior[u]
        u = u.astype(np.int64)
        if len(u) > top:
            keep = np.argpartition(-s, top - 1)[:top]
            sel_r, sel_s = u[keep], s[keep]
        else:
            sel_r, sel_s = u, s
        o = np.lexsort((sel_r, -sel_s))
        return LexicalResult(sel_r[o], sel_s[o], terms, int(len(u)))


# ---------------------------------------------------------------- 單例

_INDEX: dict[str, TitleIndex] = {}
_INDEX_LOCK = threading.Lock()


def index_dir_for(store) -> Path:
    return Path(store.cache_dir) / "search"


def get_title_index(store) -> TitleIndex:
    """依 store 的 cache_dir 取得（並快取）標題索引；不存在時 raise SearchIndexMissing。"""
    key = str(index_dir_for(store))
    with _INDEX_LOCK:
        idx = _INDEX.get(key)
        if idx is None:
            idx = _INDEX[key] = TitleIndex(index_dir_for(store), n_expected=store.n)
        return idx

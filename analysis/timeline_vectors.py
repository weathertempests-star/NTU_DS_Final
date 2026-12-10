"""
Part D 時間軸資料準備 (step 2)：用標題向量算出時間軸指標。
用法 (usage): python timeline_vectors.py <arxiv 資料夾> <cache 資料夾>
需要先跑 timeline_scan.py。輸出放在 <cache>/views/：
  category_<label>.json  每年篇數、主題漂移 (drift)、代表論文、共現類別比例
  author.json            作者每年篇數、drift、代表論文、類別組成、共同作者、同期相似研究
  seed_<name>.json       種子論文的擴散曲線、每年最相似論文、跨類別擴散、前人研究
每個「代表論文」都是一次 filtered exact search：查詢向量 = 重心，篩選 = 實體 ∧ 時間窗。
"""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np

SEEDS = {"gan": 531544, "attention": 858497}       # 種子論文的 row id
CATEGORIES = ["cs.CL", "cs.CR"]
AUTHOR_NAME = "Yoshua Bengio"
TAUS = (0.5, 0.6, 0.7)                             # 擴散曲線的相似度門檻
CO_LABELS = ["cs.LG", "cs.AI", "cs.IR", "cs.CV", "cs.SD", "stat.ML"]


class VectorFile:
    """以一般檔案讀取 vectors.npy（不用 mmap）；掛載磁碟讀取失敗時可重試。"""

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            version = np.lib.format.read_magic(f)
            shape, _, dtype = np.lib.format._read_array_header(f, version)
            self.offset = f.tell()
        self.n, self.d = shape
        self.row_bytes = self.d * np.dtype(dtype).itemsize

    def __len__(self):
        return self.n

    def _read(self, f, start, count, tries=3):
        """從第 start 筆起讀 count 筆；資料不足就重開檔案再讀。"""
        for _ in range(tries):
            f.seek(self.offset + start * self.row_bytes)
            buf = f.read(count * self.row_bytes)
            if len(buf) == count * self.row_bytes:
                return np.frombuffer(buf, dtype=np.float32).reshape(count, self.d)
            f = open(self.path, "rb")
        raise IOError(f"short read at row {start}")

    def range(self, start, stop):
        """讀連續的 rows [start, stop)。"""
        with open(self.path, "rb") as f:
            return self._read(f, start, min(stop, self.n) - start)

    def rows(self, rows):
        """讀指定的 rows（依原順序回傳）。"""
        rows = np.asarray(rows)
        out = np.empty((len(rows), self.d), dtype=np.float32)
        with open(self.path, "rb") as f:
            for i in np.argsort(rows):
                out[i] = self._read(f, int(rows[i]), 1)[0]
        return out


def unit(v):
    """L2 normalize（向量或矩陣的每一列）。"""
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def yearly_centroids(V, years, min_n):
    """每年的重心向量；篇數少於 min_n 的年份跳過。"""
    return {int(y): unit(V[years == y].mean(axis=0))
            for y in np.unique(years) if (years == y).sum() >= min_n}


def drift(cents):
    """相鄰兩年重心的 cosine 距離 (1 - cos)。"""
    ys = sorted(cents)
    return {y2: round(float(1 - cents[y1] @ cents[y2]), 4) for y1, y2 in zip(ys, ys[1:])}


def top_in_year(V, years, rows, titles, cents, k):
    """每年在該年內做 exact top-k，查詢向量 = 該年重心。"""
    out = {}
    for y, c in cents.items():
        idx = np.flatnonzero(years == y)
        best = idx[np.argsort(-(V[idx] @ c))[:k]]
        out[y] = [{"row": int(rows[i]), "title": titles[i], "score": round(float(V[i] @ c), 3)} for i in best]
    return out


def full_pass(X, Q, chunk=200_000):
    """對全部向量計算與每個查詢向量的相似度（exact，不做篩選）。"""
    S = np.empty((len(X), len(Q)), dtype=np.float32)
    for a in range(0, len(X), chunk):
        S[a:a + chunk] = X.range(a, a + chunk) @ Q.T
    return S


def top_rows(scores, mask, k):
    """在 mask 內取分數最高的 k 個 row（filtered exact top-k）。"""
    idx = np.flatnonzero(mask)
    if len(idx) > k:
        idx = idx[np.argpartition(-scores[idx], k)[:k]]
    return idx[np.argsort(-scores[idx])]


def read_line(path, offset, tries=3):
    """讀單筆 payload；掛載磁碟偶爾回傳空資料，所以重開檔案再試。"""
    for _ in range(tries):
        with open(path, "rb") as f:
            f.seek(offset)
            line = f.readline()
        if line.strip():
            return json.loads(line)
    raise IOError(f"cannot read payload at byte {offset}")


def read_payloads(path, offsets, rows):
    """用 byte offset 直接讀指定 rows 的 payload（不必載入 3.6 GB）。"""
    out = {}
    with open(path, "rb") as f:
        for r in sorted({int(x) for x in rows}):
            f.seek(int(offsets[r]))
            line = f.readline()
            out[r] = json.loads(line) if line.strip() else read_line(path, int(offsets[r]))
    return out


def short(p):
    """論文的精簡資訊：標題、第一作者、類別。"""
    first = p["authors_parsed"][0] if p.get("authors_parsed") else ["", ""]
    return {"title": " ".join(p["title"].split()), "first_author": f"{first[1]} {first[0]}".strip(),
            "labels": p.get("labels") or []}


def category_view(X, cache, payload_path, offsets, label):
    """類別時間軸：篇數、drift、代表論文、共現類別比例。"""
    d = json.loads((cache / f"cat_{label}.json").read_text(encoding="utf-8"))
    rows, years = np.asarray(d["rows"]), np.asarray(d["ym"]) // 100
    V = X.rows(rows)
    cents = yearly_centroids(V, years, 20)
    pays = read_payloads(payload_path, offsets, rows)
    co = {int(y): {lab: 0 for lab in CO_LABELS} for y in np.unique(years)}
    for r, y in zip(rows, years):
        for lab in pays[int(r)].get("labels") or []:
            if lab in co[int(y)]:
                co[int(y)][lab] += 1
    counts = Counter(int(y) for y in years)
    return {"label": label, "counts": dict(sorted(counts.items())), "drift": drift(cents),
            "reps": top_in_year(V, years, rows, d["title"], cents, 5), "co_labels": co}


def author_view(X, cache, payload_path, offsets, years_all, S, cols):
    """作者時間軸：篇數、drift、代表論文、類別組成、共同作者、同期相似研究。"""
    a = json.loads((cache / "author.json").read_text(encoding="utf-8"))
    rows, years = np.asarray(a["rows"]), np.asarray(a["ym"]) // 100
    V = X.rows(rows)
    cents = yearly_centroids(V, years, 5)
    mix = {}
    for y, labs in zip(years, a["labels"]):
        mix.setdefault(int(y), Counter()).update(labs)
    co = {}
    for y, names in zip(years, a["coauthors"]):
        co.setdefault(int(y), Counter()).update(n for n in names if "Bengio" not in n or "Yoshua" not in n)
    peers = {}
    not_author = np.ones(len(years_all), dtype=bool)
    not_author[rows] = False
    for y, j in cols.items():
        top = top_rows(S[:, j], (years_all == y) & not_author, 30)
        pays = read_payloads(payload_path, offsets, top)
        names = Counter(n for r in top for n in
                        (" ".join(x for x in (q[1], q[0]) if x) for q in pays[int(r)]["authors_parsed"]))
        peers[y] = {"authors": names.most_common(5),
                    "papers": [dict(short(pays[int(r)]), row=int(r), score=round(float(S[r, j]), 3)) for r in top[:5]]}
    return {"name": AUTHOR_NAME, "counts": dict(sorted(Counter(int(y) for y in years).items())),
            "drift": drift(cents), "reps": top_in_year(V, years, rows, a["title"], cents, 3),
            "label_mix": {y: c.most_common(6) for y, c in sorted(mix.items())},
            "coauthors": {y: c.most_common(5) for y, c in sorted(co.items())}, "peers": peers}


def seed_view(s, seed_row, ym_all, payload_path, offsets):
    """種子論文：擴散曲線、每年最相似論文、跨類別擴散、前人研究。"""
    seed_ym = int(ym_all[seed_row])
    after = ym_all > seed_ym
    years_all = ym_all // 100
    curve = {str(t): {int(y): int(((years_all == y) & after & (s > t)).sum())
                      for y in range(seed_ym // 100, 2023)} for t in TAUS}
    per_year, spread = {}, {}
    for y in range(seed_ym // 100, 2023):
        top = top_rows(s, (years_all == y) & after, 3)
        pays = read_payloads(payload_path, offsets, top)
        per_year[y] = [dict(short(pays[int(r)]), row=int(r), score=round(float(s[r]), 3)) for r in top]
    hits = top_rows(s, after & (s > 0.6), 20_000)
    pays = read_payloads(payload_path, offsets, hits)
    for r in hits:
        labs = pays[int(r)].get("labels") or ["?"]
        spread.setdefault(int(years_all[r]), Counter())[labs[0]] += 1
    prior = top_rows(s, ym_all < seed_ym, 5)
    pp = read_payloads(payload_path, offsets, list(prior) + [seed_row])
    return {"seed": dict(short(pp[seed_row]), row=seed_row, ym=seed_ym), "curve": curve,
            "top_per_year": per_year, "spread": {y: c.most_common(8) for y, c in sorted(spread.items())},
            "prior": [dict(short(pp[int(r)]), row=int(r), ym=int(ym_all[r]), score=round(float(s[r]), 3))
                      for r in prior],
            "tail": {str(t): int((s > t).sum()) for t in (0.5, 0.6, 0.7, 0.8)}}


def main(folder, cache):
    folder, cache = Path(folder), Path(cache)
    out = cache / "views"
    out.mkdir(exist_ok=True)
    X = VectorFile(folder / "vectors.npy")
    payload_path = folder / "payloads.jsonl"
    offsets = np.load(cache / "line_offsets.npy")
    ym_all = np.load(cache / "v1_ym.npy")
    years_all = ym_all // 100

    for label in CATEGORIES:
        v = category_view(X, cache, payload_path, offsets, label)
        (out / f"category_{label}.json").write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")

    a = json.loads((cache / "author.json").read_text(encoding="utf-8"))
    arows, ayears = np.asarray(a["rows"]), np.asarray(a["ym"]) // 100
    acents = yearly_centroids(X.rows(arows), ayears, 5)
    seeds = [unit(X.rows([r])[0]) for r in SEEDS.values()]
    Q = np.stack(seeds + [acents[y] for y in sorted(acents)])
    S = full_pass(X, Q)
    cols = {y: len(SEEDS) + i for i, y in enumerate(sorted(acents))}

    v = author_view(X, cache, payload_path, offsets, years_all, S, cols)
    (out / "author.json").write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    for j, (name, row) in enumerate(SEEDS.items()):
        v = seed_view(S[:, j], row, ym_all, payload_path, offsets)
        (out / f"seed_{name}.json").write_text(json.dumps(v, ensure_ascii=False), encoding="utf-8")
    print("done")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])

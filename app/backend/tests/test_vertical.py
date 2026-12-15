"""WP4 縱向查詢服務的單元測試（只用小型資料 Dataset/arxiv_small）。

- 時間邊界：前人研究 v1_ts < 種子、後續發展 v1_ts > 種子，同一秒的兩欄都不出現。
- 去重：種子、同名標題、重複 arXiv id、同一個 OpenAlex work。
- 補抓：去重後不足 k 筆時加倍候選數；符合條件的列用完時標示 exhausted。
- 性質測試：200 個隨機種子，每筆結果都滿足時間與範圍條件。
「合成種子」：複製小型資料的衍生陣列（向量共用），改寫指定列的 v1_ts、arXiv id 或標題，
製造同秒、同名、重複 id 的情況。OpenAlex 表寫在暫存目錄（config.DATA_CACHE_DIR 指向它）。

執行：.venv/bin/python -m pytest app/backend/tests/test_vertical.py -q
"""
import json

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend import config
from app.backend.data.store import DataStore
from app.backend.engine.exact import ExactEngine
from app.backend.engine.filters import eligible_rows
from app.backend.services import vertical as svc

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"

pytestmark = pytest.mark.skipif(not (SMALL_CACHE / "v1_ts.npy").exists() or
                                not (SMALL_DATA / "vectors.npy").exists(),
                                reason="small dataset not prepared")


@pytest.fixture(scope="module")
def store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    yield s
    s.close()


@pytest.fixture(scope="module")
def engine(store):
    return ExactEngine(store)


@pytest.fixture(autouse=True)
def oa_dir(tmp_path, monkeypatch):
    """OpenAlex 讀取指向空的暫存目錄（預設沒有表）；測試可在裡面建表。"""
    from app.backend.openalex import store as oa_store
    d = tmp_path / "cache"
    d.mkdir()
    monkeypatch.setattr(config, "DATA_CACHE_DIR", d)
    oa_store.reset_cache()
    yield d
    oa_store.reset_cache()


class SynthStore(DataStore):
    """小型資料的副本：向量與基底共用（唯讀），v1_ts、arXiv id、標題可改寫。"""

    def __init__(self, base: DataStore, v1: dict | None = None, arxiv: dict | None = None,
                 titles: dict | None = None):
        super().__init__(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE, load_vectors=False)
        self.X = base.X
        for r, t in (v1 or {}).items():
            self.v1_ts[r] = t
        if arxiv:
            ids = self.arxiv_ids.astype(object)
            for r, a in arxiv.items():
                ids[r] = a.encode() if isinstance(a, str) else a
            self.arxiv_ids = np.array(ids.tolist(), dtype="S")
        self._titles = dict(titles or {})

    def payload(self, row: int) -> dict:
        p = super().payload(row)
        if int(row) in self._titles:
            p["title"] = self._titles[int(row)]
        return p


def neighbours(store, seed: int, n: int) -> np.ndarray:
    """種子在全部資料中的前 n 個近鄰（不含自己），依相似度遞減。"""
    s = store.X @ store.X[seed]
    s[seed] = -np.inf
    return np.argsort(-s, kind="stable")[:n]


def rows_of(col) -> list[int]:
    return [p["row"] for p in col["results"]]


def dropped(col, reason=None) -> list[int]:
    return [d["row"] for d in col["dropped"] if reason is None or d["reason"] == reason]


SEED = 120000


# ---- 基本 ----

def test_normalize_title():
    assert svc.normalize_title("  Generative Adversarial\nNetworks! ") == "generativeadversarialnetworks"
    assert svc.normalize_title("GENERATIVE-adversarial networks") == "generativeadversarialnetworks"
    assert svc.normalize_title(None) == ""


def test_basic_shape_and_queryinfo(store, engine):
    out = svc.vertical(SEED, store=store, engine=engine, k=10, candidates=30)
    t0 = int(store.v1_ts[SEED])
    assert out["seed"]["row"] == SEED and "abstract" in out["seed"]
    assert out["scope"] == {"scope": "all", "category": None}
    for direction, op in (("before", "lt"), ("after", "gt")):
        col = out[direction]
        q = col["query"]
        assert q["filter"] == {"and": [{"v1_ts": {"range": {op: t0}}}]}
        assert json.loads(json.dumps(q["filter"])) == q["filter"]           # 可序列化
        assert q["vector"] == f"seed row {SEED}"
        assert q["engine"] == "exact" and q["source"] == "live" and q["k"] == 30
        assert q["eligible"] == len(eligible_rows(store, q["filter"]))
        assert len(col["results"]) == 10 and not col["exhausted"]
        for p in col["results"]:
            assert set(p) >= {"row", "arxiv_id", "title", "authors", "labels", "v1", "v1_ts",
                              "importance", "similarity", "evidence"}
            assert p["evidence"] == {"cites_seed": None, "cited_by_seed": None}
            assert p["importance"]["source"] == "none"
    assert svc.check_result_invariants(store, out) == []
    # 排序與暴力計算一致（沒有被去重時就是 filtered top-k）
    s = store.X.astype(np.float64) @ store.X[SEED].astype(np.float64)
    before = np.flatnonzero(store.v1_ts < t0)
    ref = before[np.lexsort((before, -s[before]))][:10]
    assert rows_of(out["before"]) == ref.tolist()


def test_counts_match_bruteforce(store, engine):
    t0 = int(store.v1_ts[SEED])
    out = svc.vertical(SEED, store=store, engine=engine)
    assert out["before"]["query"]["eligible"] == int(((store.v1_ts >= 0) & (store.v1_ts < t0)).sum())
    assert out["after"]["query"]["eligible"] == int((store.v1_ts > t0).sum())


# ---- 時間邊界 ----

def test_natural_same_second_excluded(store, engine):
    """小型資料中真的有同一秒投稿的列：以其中一篇為種子，另一篇兩欄都不能出現。"""
    vals, idx, cnt = np.unique(store.v1_ts, return_index=True, return_counts=True)
    t = vals[np.flatnonzero(cnt >= 2)[0]]
    same = np.flatnonzero(store.v1_ts == t)
    seed = int(same[0])
    out = svc.vertical(seed, store=store, engine=engine, k=20)
    got = set(rows_of(out["before"])) | set(rows_of(out["after"]))
    assert not got & set(same.tolist())
    assert out["before"]["query"]["eligible"] + out["after"]["query"]["eligible"] == store.n - len(same)


@pytest.mark.parametrize("delta, where", [(0, None), (-1, "before"), (1, "after")])
def test_synthetic_boundary(store, delta, where):
    """把最近鄰的 v1_ts 設成 種子 + delta：0 → 兩欄都沒有；−1 → 前人第 1 名；+1 → 後續第 1 名。"""
    nb = int(neighbours(store, SEED, 1)[0])
    t0 = int(store.v1_ts[SEED])
    syn = SynthStore(store, v1={nb: t0 + delta})
    try:
        out = svc.vertical(SEED, store=syn, engine=ExactEngine(syn), k=10)
        for d in ("before", "after"):
            rows = rows_of(out[d])
            if d == where:
                assert rows[0] == nb
                assert out[d]["results"][0]["v1_ts"] == t0 + delta
            else:
                assert nb not in rows
        assert svc.check_result_invariants(syn, out) == []
    finally:
        syn.close()


def test_earliest_seed_has_empty_before(store, engine):
    seed = int(np.argmin(store.v1_ts))
    out = svc.vertical(seed, store=store, engine=engine, k=10)
    assert out["before"]["results"] == []
    assert out["before"]["query"]["eligible"] == int((store.v1_ts < store.v1_ts[seed]).sum())
    assert out["before"]["exhausted"]
    assert len(out["after"]["results"]) == 10


def test_few_eligible_returns_actual_count(store, engine):
    """種子前面只有 3 篇：回傳 3 筆並標示 exhausted。"""
    order = np.argsort(store.v1_ts, kind="stable")
    ts = store.v1_ts[order]
    i = 3
    while ts[i] == ts[i - 1]:
        i += 1
    seed = int(order[i])
    n_before = int((store.v1_ts < store.v1_ts[seed]).sum())
    out = svc.vertical(seed, store=store, engine=engine, k=10)
    assert len(out["before"]["results"]) == n_before <= 9
    assert out["before"]["exhausted"]


# ---- 去重 ----

def test_same_title_dropped(store):
    """前人研究的第 1 名改成與種子同名（大小寫、標點不同）→ 被移除，仍回傳 k 筆。"""
    nb = neighbours(store, SEED, 3)
    t0 = int(store.v1_ts[SEED])
    seed_title = store.payload(SEED)["title"]
    weird = "  " + seed_title.upper().replace(" ", " -- ") + "!!"
    syn = SynthStore(store, v1={int(nb[0]): t0 - 5, int(nb[1]): t0 + 5},
                     titles={int(nb[0]): weird, int(nb[1]): seed_title.lower()})
    try:
        out = svc.vertical(SEED, store=syn, engine=ExactEngine(syn), k=10)
        assert dropped(out["before"], svc.DROP_TITLE) == [int(nb[0])]
        assert dropped(out["after"], svc.DROP_TITLE) == [int(nb[1])]
        assert int(nb[0]) not in rows_of(out["before"]) and int(nb[1]) not in rows_of(out["after"])
        assert len(out["before"]["results"]) == len(out["after"]["results"]) == 10
        assert svc.check_result_invariants(syn, out) == []
    finally:
        syn.close()


def test_duplicate_arxiv_ids_dropped(store, engine):
    """前人研究中：第 2 名的 id 改成第 1 名的、第 3 名的 id 改成種子的 → 都被移除。"""
    base = svc.vertical(SEED, store=store, engine=engine, k=10)
    r1, r2, r3 = rows_of(base["before"])[:3]
    syn = SynthStore(store, arxiv={r2: store.arxiv_id(r1), r3: store.arxiv_id(SEED)})
    try:
        out = svc.vertical(SEED, store=syn, engine=ExactEngine(syn), k=10)
        rows = rows_of(out["before"])
        assert rows[0] == r1 and r2 not in rows and r3 not in rows
        assert sorted(dropped(out["before"], svc.DROP_ARXIV)) == sorted([r2, r3])
        assert len(rows) == 10
        assert svc.check_result_invariants(syn, out) == []
    finally:
        syn.close()


def _write_openalex(db_dir, recs: dict):
    """recs: {row: (status, openalex_id, refs)}"""
    from app.backend.openalex import common
    con = common.open_rw(db_dir / common.DB_NAME)
    for r, (status, wid, refs) in recs.items():
        con.execute("INSERT OR REPLACE INTO works(row, arxiv_id, status, openalex_id, cited_by_count, "
                    "refs_json) VALUES (?,?,?,?,?,?)",
                    (r, f"x{r}", status, wid, 100 + r % 7, json.dumps(refs)))
    con.commit()
    con.close()


def test_same_openalex_work_dropped_and_evidence(store, engine, oa_dir):
    """r1 與種子同一個 work → 移除；r3 與 r2 同一個 work → 移除較後面的；引用證據照實附上。"""
    base = svc.vertical(SEED, store=store, engine=engine, k=10)
    r1, r2, r3, r4, r5 = rows_of(base["before"])[:5]
    a1 = rows_of(base["after"])[0]
    _write_openalex(oa_dir, {
        SEED: ("ok", "W100", ["W4"]),               # 種子引用 r4
        r1: ("ok", "W100", ["W9"]),
        r2: ("ok", "W2", []),
        r3: ("ok", "W2", ["W7"]),
        r4: ("ok", "W4", ["W8"]),                   # r4 沒引用種子
        r5: ("not_found", None, []),
        a1: ("ok", "W50", ["W100"]),                # 後續第 1 名引用種子
    })
    out = svc.vertical(SEED, store=store, engine=engine, k=10)
    rows = rows_of(out["before"])
    assert r1 not in rows and r3 not in rows and r2 in rows
    assert sorted(dropped(out["before"], svc.DROP_OPENALEX)) == sorted([r1, r3])
    assert len(rows) == 10
    ev = {p["row"]: p["evidence"] for p in out["before"]["results"]}
    assert ev[r4] == {"cites_seed": False, "cited_by_seed": True}
    assert ev[r2] == {"cites_seed": None, "cited_by_seed": False}    # r2 的參考文獻清單為空
    assert ev[r5] == {"cites_seed": None, "cited_by_seed": None}
    imp = {p["row"]: p["importance"] for p in out["before"]["results"]}
    assert imp[r2]["source"] == "openalex" and imp[r5]["source"] == "none"
    a = out["after"]["results"][0]
    assert a["row"] == a1 and a["evidence"]["cites_seed"] is True


def test_openalex_unavailable(store, engine, monkeypatch):
    """openalex 模組 import 失敗時：不去重 work、證據為 null，不丟例外。"""
    monkeypatch.setattr(svc, "_openalex_get_work", lambda: None)
    monkeypatch.setattr(svc, "_openalex_citation_evidence", lambda: None)
    out = svc.vertical(SEED, store=store, engine=engine)
    assert all(p["evidence"] == svc.NO_EVIDENCE for p in out["before"]["results"])


# ---- 補抓 ----

def test_refetch_doubles_candidates(store, engine):
    """前人研究的前 12 名都改成同一個 arXiv id → 只留 1 筆；candidates=5 時要補抓到 k=10。"""
    base = svc.vertical(SEED, store=store, engine=engine, k=20, candidates=20)
    top = rows_of(base["before"])[:12]
    dup = store.arxiv_id(top[0])
    syn = SynthStore(store, arxiv={r: dup for r in top[1:]})
    try:
        out = svc.vertical(SEED, store=syn, engine=ExactEngine(syn), k=10, candidates=5)
        col = out["before"]
        q = col["query"]
        assert len(col["results"]) == 10
        # 初始候選數 = max(candidates, k) = 10：前 10 名只留 1 筆 → 20（留 9 筆）→ 40
        assert q["rounds"] == 3 and q["k"] == 40
        assert sorted(dropped(col, svc.DROP_ARXIV)) == sorted(top[1:])
        assert rows_of(col)[0] == top[0]
        assert out["after"]["query"]["rounds"] == 1
    finally:
        syn.close()


def test_candidates_cap(store, engine, monkeypatch):
    monkeypatch.setattr(svc, "MAX_CANDIDATES", 8)
    base = svc.vertical(SEED, store=store, engine=engine, k=8, candidates=8)
    top = rows_of(base["before"])
    syn = SynthStore(store, arxiv={r: store.arxiv_id(top[0]) for r in top[1:]})
    try:
        out = svc.vertical(SEED, store=syn, engine=ExactEngine(syn), k=5, candidates=4)
        q = out["before"]["query"]
        assert q["k"] == 8 and q["rounds"] == 2 and len(out["before"]["results"]) == 1
        assert not out["before"]["exhausted"]
    finally:
        syn.close()


# ---- 範圍 ----

def test_scope_category_default_first_label(store, engine):
    out = svc.vertical(SEED, scope="category", store=store, engine=engine)
    cat = store.labels_vocab[int(store.first_label[SEED])]
    assert out["scope"]["category"] == cat
    t0 = int(store.v1_ts[SEED])
    assert out["before"]["query"]["filter"] == {"and": [{"v1_ts": {"range": {"lt": t0}}},
                                                        {"labels": {"match": {"value": cat}}}]}
    assert out["after"]["query"]["eligible"] == int((store.v1_ts[store.label_rows(cat)] > t0).sum())
    assert svc.check_result_invariants(store, out) == []


def test_scope_value_overrides(store, engine):
    out = svc.vertical(SEED, scope="category", scope_value="cs.LG", store=store, engine=engine)
    assert out["scope"]["category"] == "cs.LG"
    assert all("cs.LG" in p["labels"] for d in ("before", "after") for p in out[d]["results"])
    # scope=all 時忽略 scope_value
    out = svc.vertical(SEED, scope="all", scope_value="cs.LG", store=store, engine=engine)
    assert out["scope"]["category"] is None


def test_invalid_inputs(store, engine):
    with pytest.raises(ValueError):
        svc.vertical(SEED, scope="category", scope_value="no.such", store=store, engine=engine)
    with pytest.raises(ValueError):
        svc.vertical(SEED, scope="author", store=store, engine=engine)
    with pytest.raises(ValueError):
        svc.vertical(SEED, k=0, store=store, engine=engine)
    with pytest.raises(IndexError):
        svc.vertical(store.n, store=store, engine=engine)


# ---- 性質測試 ----

def test_property_200_random_seeds(store, engine):
    rng = np.random.default_rng(20261210)
    seeds = rng.choice(store.n, size=200, replace=False)
    violations = []
    for i, seed in enumerate(seeds.tolist()):
        mode = i % 3
        kw = {}
        if mode == 1:
            kw = {"scope": "category"}
        elif mode == 2:
            labs = store.payload(seed).get("labels") or ["cs.LG"]
            kw = {"scope": "category", "scope_value": labs[rng.integers(len(labs))]}
        k = int(rng.integers(1, 21))
        out = svc.vertical(seed, store=store, engine=engine, k=k, candidates=int(rng.integers(1, 40)), **kw)
        violations += [f"seed {seed}: {e}" for e in svc.check_result_invariants(store, out)]
        for d in ("before", "after"):
            col = out[d]
            if len(col["results"]) < k:
                assert col["exhausted"] or col["query"]["k"] == svc.MAX_CANDIDATES, (seed, d)
    assert violations == []


# ---- joint（先套範圍、算一次分數再分前後）與 per_column（前後各查一次）一致 ----

class _PerColumnExact:
    """包一層 ExactEngine：不是 ExactEngine 的實例，所以 vertical 走 per_column 路線（舊做法）。"""

    def __init__(self, inner):
        self.inner, self.name = inner, inner.name

    def search(self, q, flt, k):
        return self.inner.search(q, flt, k)


def _comparable(col) -> dict:
    q = col["query"]
    return {"rows": rows_of(col), "sims": [p["similarity"] for p in col["results"]],
            "dropped": col["dropped"], "exhausted": col["exhausted"],
            **{f: q[f] for f in ("filter", "eligible", "k", "requested_k", "rounds", "engine")}}


def test_joint_matches_per_column(store, engine):
    rng = np.random.default_rng(20261215)
    seeds = rng.choice(store.n, size=40, replace=False).tolist()
    seeds += [int(np.argmin(store.v1_ts)), int(np.argmax(store.v1_ts)), SEED]
    old = _PerColumnExact(engine)
    for i, seed in enumerate(seeds):
        kw = {} if i % 2 == 0 else {"scope": "category"}
        k = int(rng.integers(1, 30))
        cand = int(rng.integers(1, 60))
        a = svc.vertical(seed, store=store, engine=engine, k=k, candidates=cand, **kw)
        b = svc.vertical(seed, store=store, engine=old, k=k, candidates=cand, **kw)
        for d in ("before", "after"):
            assert a[d]["query"]["path"] == "joint" and b[d]["query"]["path"] == "per_column"
            assert _comparable(a[d]) == _comparable(b[d]), (seed, d, kw)


def test_joint_refetch_does_not_rescan(store, engine):
    """joint 補抓只取已排好的前段：回合數照舊計算，耗時只算一次共用內積。"""
    base = svc.vertical(SEED, store=store, engine=engine, k=20, candidates=20)
    top = rows_of(base["before"])[:12]
    syn = SynthStore(store, arxiv={r: store.arxiv_id(top[0]) for r in top[1:]})
    try:
        out = svc.vertical(SEED, store=syn, engine=ExactEngine(syn), k=10, candidates=5)
        q = out["before"]["query"]
        assert q["path"] == "joint" and q["rounds"] == 3 and q["k"] == 40
        assert q["shared_ms"] <= q["latency_ms"] <= out["total_ms"]
    finally:
        syn.close()


# ---- API ----

def test_api(store, engine, monkeypatch):
    from app.backend.api import vertical as api
    orig = svc.vertical
    monkeypatch.setattr(svc, "vertical", lambda *a, **kw: orig(*a, **{**kw, "store": store, "engine": engine}))
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    c = TestClient(app)
    r = c.post("/api/vertical", json={"seed_row": SEED, "scope": "all", "scope_value": None,
                                      "k": 5, "candidates": 30})
    assert r.status_code == 200
    body = r.json()
    assert set(body) >= {"seed", "before", "after"}
    assert len(body["before"]["results"]) == 5 and body["before"]["query"]["filter"]["and"]
    assert c.post("/api/vertical", json={"seed_row": store.n}).status_code == 404
    assert c.post("/api/vertical", json={"seed_row": SEED, "scope": "category",
                                         "scope_value": "no.such"}).status_code == 422
    assert c.post("/api/vertical", json={"seed_row": SEED, "k": 0}).status_code == 422

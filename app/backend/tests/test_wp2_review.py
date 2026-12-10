"""WP2 審查補充的對抗性測試（只用小型資料 Dataset/arxiv_small，不連網）。

涵蓋原測試較薄的地方：非有限 query、超大整數邊界、巢狀 and、回傳陣列不可與 store 共用記憶體、
近似同分的排序穩定、dense 路徑的區塊邊界、Paper JSON 形狀、多執行緒讀 payload、
WP5 import 出錯時的容錯、以及整條路徑不連網。

執行：.venv/bin/python -m pytest app/backend/tests/test_wp2_review.py -q
"""
import json
import socket
import sys
import threading
import types
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend import config
from app.backend.data import store as store_mod
from app.backend.data.store import DataStore
from app.backend.engine import exact
from app.backend.engine.exact import ExactEngine
from app.backend.engine.filters import eligible_rows

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"

PAPER_KEYS = {"row", "arxiv_id", "title", "authors", "labels", "v1", "v1_ts", "doi", "abstract", "importance"}
IMPORTANCE_KEYS = {"cited_by_count", "percentile", "openalex_percentile", "source"}


@pytest.fixture(autouse=True)
def small_config(monkeypatch):
    """所有測試都把 config 指向小型資料（WP5 的 importance 會讀 config.DATA_CACHE_DIR）。"""
    monkeypatch.setattr(config, "ARXIV_DATA_DIR", SMALL_DATA)
    monkeypatch.setattr(config, "DATA_CACHE_DIR", SMALL_CACHE)


LOOPBACK = ("127.0.0.1", "::1")   # Windows 的 asyncio 事件迴圈用本機 socketpair 建立自我管道


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """任何對外連線嘗試都直接失敗：WP2 的路徑不可連網（只放行本機 loopback）。"""
    real_connect = socket.socket.connect

    def refuse(*a, **k):
        raise AssertionError("network access attempted")

    def connect(self, addr, *a, **k):
        if isinstance(addr, tuple) and addr and addr[0] in LOOPBACK:
            return real_connect(self, addr, *a, **k)
        refuse()
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", refuse)


@pytest.fixture(scope="module")
def store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    yield s
    s.close()


def fake_store(X: np.ndarray, v1_ts=None) -> DataStore:
    """不讀檔的 DataStore（只有引擎需要的欄位）。"""
    n = len(X)
    s = DataStore.__new__(DataStore)
    s.n, s.X = n, X
    s.v1_ts = np.arange(n, dtype=np.int64) if v1_ts is None else v1_ts
    s.update_date_ts = np.arange(n, dtype=np.int64)
    s.labels_vocab, s.label_index = [], {}
    s._sorted, s._sorted_lock = {}, threading.Lock()
    s._payload_fd = None
    return s


def canonical_brute(X, q, rows, k):
    """參考：float64 內積轉 float32（與位置無關），依（分數降冪、row 升冪）取前 k。"""
    q = np.asarray(q, np.float32)
    q = (q / np.linalg.norm(q)).astype(np.float32)
    s = (X[rows].astype(np.float64) @ q.astype(np.float64)).astype(np.float32)
    order = np.lexsort((rows, -s))[:k]
    return rows[order], s[order]


# ---- 引擎 ----

@pytest.mark.parametrize("bad", ["nan", "inf", "-inf"])
def test_non_finite_query_raises(store, bad):
    """NaN／inf query（例如空集合取平均的 centroid）不可默默回空結果。"""
    q = store.X[0].copy()
    q[5] = float(bad)
    with pytest.raises(ValueError):
        ExactEngine(store).search(q, None, 5)


def test_query_shapes_and_k_types(store):
    eng = ExactEngine(store)
    ref = eng.search(store.X[7], None, 5)
    assert np.array_equal(eng.search(store.X[7].tolist(), None, 5).rows, ref.rows)
    assert np.array_equal(eng.search(store.X[7][None, :], None, 5).rows, ref.rows)
    assert np.array_equal(eng.search(store.X[7], None, np.int64(5)).rows, ref.rows)
    assert np.array_equal(eng.search(store.X[7].astype(np.float64), None, 5).rows, ref.rows)
    with pytest.raises(ValueError):
        eng.search(np.stack([store.X[0], store.X[1]]), None, 5)


def test_k_larger_than_eligible_returns_all_sorted():
    rng = np.random.default_rng(1)
    X = rng.normal(size=(500, 384)).astype(np.float32)
    X /= np.linalg.norm(X, axis=1, keepdims=True)
    eng = ExactEngine(fake_store(X))
    res = eng.search(X[3], None, 10_000)
    assert len(res.rows) == 500 and len(set(res.rows.tolist())) == 500
    ref_rows, ref_s = canonical_brute(X, X[3], np.arange(500), 10_000)
    assert np.array_equal(res.rows, ref_rows) and np.array_equal(res.scores, ref_s)


@pytest.mark.parametrize("dense_ratio", [0.0, 2.0])
@pytest.mark.parametrize("block", [64, 257, 100_000])
def test_near_ties_match_canonical_order(monkeypatch, dense_ratio, block):
    """大量分數只差 1e-7 級的近似同分：任何路徑與區塊大小都要和 canonical 參考完全一致。"""
    rng = np.random.default_rng(5)
    n, d = 3000, 384
    base = rng.normal(size=d).astype(np.float32)
    base /= np.linalg.norm(base)
    X = np.repeat(base[None, :], n, axis=0) + rng.normal(scale=1e-5, size=(n, d)).astype(np.float32)
    X[::7] = rng.normal(size=(len(X[::7]), d))                       # 混入一般向量
    X /= np.linalg.norm(X, axis=1, keepdims=True)
    X = X.astype(np.float32)
    monkeypatch.setattr(exact, "DENSE_RATIO", dense_ratio)
    monkeypatch.setattr(exact, "BLOCK_ROWS", block)
    monkeypatch.setattr(exact, "GATHER_CHUNK", max(1, block // 3))
    eng = ExactEngine(fake_store(X))
    for flt, rows in ((None, np.arange(n)),
                      ({"and": [{"v1_ts": {"range": {"gte": 1000}}}]}, np.arange(1000, n)),
                      ({"rows": {"match": {"any": list(range(0, n, 2))}}}, np.arange(0, n, 2))):
        for k in (1, 10, 137):
            res = eng.search(base, flt, k)
            ref_rows, ref_s = canonical_brute(X, base, rows, k)
            assert np.array_equal(res.rows, ref_rows), (flt, k)
            assert np.array_equal(res.scores, ref_s)


def test_dense_path_blocks_without_eligible_rows(monkeypatch):
    """dense 路徑中，elig 在某些區塊完全沒有列、或剛好落在區塊邊界上。"""
    rng = np.random.default_rng(9)
    n = 2000
    X = rng.normal(size=(n, 384)).astype(np.float32)
    X /= np.linalg.norm(X, axis=1, keepdims=True)
    monkeypatch.setattr(exact, "DENSE_RATIO", 0.0)
    monkeypatch.setattr(exact, "BLOCK_ROWS", 100)
    eng = ExactEngine(fake_store(X))
    pick = [100, 199, 200, 999, 1000, 1999]                          # 區塊邊界的兩側
    res = eng.search(X[999], {"rows": {"match": {"any": pick}}}, 10)
    ref_rows, _ = canonical_brute(X, X[999], np.array(pick), 10)
    assert np.array_equal(res.rows, ref_rows) and res.rows[0] == 999 and res.eligible == 6


# ---- filter ----

def test_huge_integer_bounds_do_not_overflow(store):
    n_all = store.n
    assert len(eligible_rows(store, {"v1_ts": {"range": {"gt": 10 ** 400}}})) == 0
    assert len(eligible_rows(store, {"v1_ts": {"range": {"lt": 10 ** 400}}})) == n_all
    assert len(eligible_rows(store, {"v1_ts": {"range": {"gte": -10 ** 400}}})) == n_all
    assert len(eligible_rows(store, {"v1_ts": {"range": {"lte": -10 ** 400}}})) == 0
    assert len(eligible_rows(store, {"v1_ts": {"range": {"gt": np.float32(np.inf)}}})) == 0
    assert len(eligible_rows(store, {"v1_ts": {"range": {"lt": np.float64(np.inf)}}})) == n_all
    got = eligible_rows(store, {"rows": {"match": {"any": [10 ** 30, 2 ** 63, -2 ** 63 - 1, 5, 5]}}})
    assert got.tolist() == [5] and got.dtype == np.int64
    assert eligible_rows(store, {"rows": {"match": {"value": 10 ** 30}}}).tolist() == []


def test_nested_and_and_empty_any(store):
    cl = store.label_rows("cs.CL").astype(np.int64)
    t = int(np.median(store.v1_ts))
    flat = eligible_rows(store, {"and": [{"labels": {"match": {"value": "cs.CL"}}},
                                         {"v1_ts": {"range": {"lt": t}}}]})
    nested = eligible_rows(store, {"and": [{"and": [{"labels": {"match": {"value": "cs.CL"}}}]},
                                           {"and": [{"v1_ts": {"range": {"lt": t}}}]}]})
    assert np.array_equal(flat, nested) and np.array_equal(flat, cl[store.v1_ts[cl] < t])
    assert len(eligible_rows(store, {"labels": {"match": {"any": []}}})) == 0
    dup = eligible_rows(store, {"labels": {"match": {"any": ["cs.CL", "cs.CL"]}}})
    assert np.array_equal(dup, cl)


def test_result_does_not_alias_store_arrays(store):
    """呼叫端就地修改 eligible_rows 的結果，不可改到 store 的 posting list 或排序索引。"""
    before_lab = store.label_rows("cs.CL").copy()
    order, sv = store.sorted_index("v1_ts")
    before_order, before_sv = order.copy(), sv.copy()
    t = int(np.median(store.v1_ts))
    for flt in ({"labels": {"match": {"value": "cs.CL"}}},
                {"v1_ts": {"range": {"lt": t}}},
                {"v1_ts": {"range": {"gt": int(store.v1_ts.max()) - 1000}}},
                {"rows": {"match": {"any": [1, 2, 3]}}}):
        got = eligible_rows(store, flt)
        got[:] = 0
    assert np.array_equal(store.label_rows("cs.CL"), before_lab)
    order, sv = store.sorted_index("v1_ts")
    assert np.array_equal(order, before_order) and np.array_equal(sv, before_sv)


# ---- DataStore／API ----

def test_paper_json_shape(store):
    p = store.paper(12345)
    assert set(p) == PAPER_KEYS and set(p["importance"]) == IMPORTANCE_KEYS
    assert isinstance(p["row"], int) and isinstance(p["v1_ts"], int) and isinstance(p["labels"], list)
    assert isinstance(p["title"], str) and isinstance(p["authors"], str)
    json.dumps(p, allow_nan=False)
    lst = store.papers(np.array([3, 1, 3]), abstract=False)
    assert [d["row"] for d in lst] == [3, 1, 3] and all("abstract" not in d for d in lst)
    assert lst[0] is not lst[2] and lst[0]["importance"] is not lst[2]["importance"]


def test_papers_empty_does_not_call_importance(store, monkeypatch):
    fake = types.ModuleType("app.backend.openalex.store")

    def importance(rows):
        raise AssertionError("should not be called")

    fake.importance = importance
    monkeypatch.setitem(sys.modules, "app.backend.openalex.store", fake)
    assert store.papers([]) == []


def test_missing_v1_paper(store, monkeypatch):
    monkeypatch.setattr(store, "v1_ts", store.v1_ts.copy())
    store.v1_ts[10] = -1
    p = store.paper(10, abstract=False)
    assert p["v1"] is None and p["v1_ts"] == -1
    json.dumps(p, allow_nan=False)


def test_importance_import_error_other_than_importerror(store, monkeypatch):
    """WP5 模組在 import 時丟出非 ImportError 的例外，/papers 也不可 500。"""
    class Exploding(types.ModuleType):
        def __getattr__(self, name):
            raise RuntimeError("broken at import")

    monkeypatch.setitem(sys.modules, "app.backend.openalex.store", Exploding("x"))
    assert store.paper(0)["importance"]["source"] == "none"


def test_concurrent_payload_reads(store):
    rows = list(range(0, store.n, 997))
    expected = [store.payload(r) for r in rows]
    with ThreadPoolExecutor(8) as ex:
        got = list(ex.map(store.payload, rows))
    assert got == expected


def test_api_out_of_range_and_bad_rows(store):
    from app.backend.api import core

    app = FastAPI()
    app.include_router(core.router, prefix="/api")
    store_mod.set_store(store)
    try:
        c = TestClient(app)
        assert c.get(f"/api/papers/{10 ** 30}").status_code in (404, 422)
        assert c.get("/api/papers/1.5").status_code == 422
        p = c.get("/api/papers/199999").json()
        assert set(p) == PAPER_KEYS and p["row"] == 199_999
    finally:
        store_mod.set_store(None)


def test_wp2_sources_do_not_touch_secrets():
    """WP2 的程式不可讀 key 或印東西（key 只能由需要的模組從 config 讀）。"""
    root = config.REPO_ROOT / "app/backend"
    for rel in ("data/store.py", "engine/base.py", "engine/exact.py", "engine/filters.py", "api/core.py"):
        src = (root / rel).read_text(encoding="utf-8")
        assert "API_KEY" not in src and "print(" not in src and "logging" not in src, rel

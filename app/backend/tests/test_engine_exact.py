"""ExactEngine 與暴力 numpy 計算的比對、引擎註冊表（只用小型資料 Dataset/arxiv_small）。

執行：.venv/bin/python -m pytest app/backend/tests/test_engine_exact.py -q
"""
import numpy as np
import pytest

from app.backend import config
from app.backend.data.store import DataStore
from app.backend.engine import base, exact
from app.backend.engine.exact import ExactEngine
from app.backend.engine.filters import eligible_rows

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"


@pytest.fixture(scope="module")
def store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    yield s
    s.close()


@pytest.fixture(scope="module")
def engine(store):
    return ExactEngine(store)


def brute_force(store, q, flt, k):
    """暴力參考：整份 X @ q，取符合的列，依（分數降冪、row 升冪）排序取前 k。"""
    q = np.asarray(q, dtype=np.float32)
    q = q / np.linalg.norm(q)
    s = (store.X.astype(np.float64) @ q.astype(np.float64))
    elig = eligible_rows(store, flt)
    rows = np.arange(store.n) if elig is None else elig
    order = np.lexsort((rows, -s[rows]))[:k]
    return rows[order], s[rows][order]


def assert_same_topk(res, ref_rows, ref_scores, atol=1e-5):
    """列與暴力結果一致；只在分數差距小於 float32 誤差的近似同分處容許順序不同。"""
    assert res.rows.dtype == np.int64 and res.scores.dtype == np.float32
    assert len(res.rows) == len(ref_rows)
    np.testing.assert_allclose(res.scores, ref_scores, atol=atol)
    diff = np.flatnonzero(res.rows != ref_rows)
    if len(diff):
        # 只有近似同分才可能換位，且集合（去掉邊界近似同分後）相同
        kth = ref_scores[-1]
        assert set(res.rows[res.scores > kth + atol]) == set(ref_rows[ref_scores > kth + atol])
        for i in diff:
            assert abs(float(res.scores[i]) - float(ref_scores[i])) < atol


def random_filter(rng, store):
    v = store.v1_ts
    lab = store.labels_vocab[rng.integers(len(store.labels_vocab))]
    t = int(v[rng.integers(store.n)])
    choice = rng.integers(6)
    if choice == 0:
        return None
    if choice == 1:
        return {"and": [{"labels": {"match": {"value": lab}}}]}                    # 稀疏 → gather
    if choice == 2:
        return {"and": [{"v1_ts": {"range": {"lt": t}}}]}                          # 依時間 → 可能密集
    if choice == 3:
        return {"and": [{"v1_ts": {"range": {"gte": t}}}, {"labels": {"match": {"value": lab}}}]}
    if choice == 4:
        return {"and": [{"rows": {"match": {"any": rng.integers(0, store.n, 40).tolist()}}}]}
    return {"and": [{"update_date_ts": {"range": {"gt": int(store.update_date_ts[rng.integers(store.n)])}}}]}


def test_matches_brute_force_random(store, engine):
    rng = np.random.default_rng(11)
    exact_equal = 0
    for i in range(60):
        row = int(rng.integers(store.n))
        q = store.X[row] if i % 2 == 0 else rng.normal(size=384).astype(np.float32)
        flt = random_filter(rng, store)
        k = int(rng.choice([1, 5, 10, 50, 200]))
        res = engine.search(q, flt, k)
        ref_rows, ref_scores = brute_force(store, q, flt, k)
        elig = eligible_rows(store, flt)
        assert res.eligible == (store.n if elig is None else len(elig))
        assert res.engine == "exact" and res.latency_ms >= 0
        assert_same_topk(res, ref_rows, ref_scores)
        exact_equal += np.array_equal(res.rows, ref_rows)
    assert exact_equal >= 55


@pytest.mark.parametrize("dense_ratio", [0.0, 2.0])
def test_both_paths_agree(store, monkeypatch, dense_ratio):
    """強制只走 block（0.0）或只走 gather（2.0），結果都和暴力一致。"""
    monkeypatch.setattr(exact, "DENSE_RATIO", dense_ratio)
    monkeypatch.setattr(exact, "GATHER_CHUNK", 1000)
    monkeypatch.setattr(exact, "BLOCK_ROWS", 7777)
    eng = ExactEngine(store)
    q = store.X[531]
    for flt in ({"and": [{"labels": {"match": {"value": "cs.CL"}}}]},
                {"and": [{"v1_ts": {"range": {"lt": int(np.median(store.v1_ts))}}}]},
                {"and": [{"rows": {"match": {"any": [5, 10, 199_999, 531]}}}]}):
        res = eng.search(q, flt, 25)
        assert_same_topk(res, *brute_force(store, q, flt, 25))


def test_seed_finds_itself_and_edge_cases(store, engine):
    row = 12345
    q = store.X[row]
    res = engine.search(q, None, 10)
    assert res.rows[0] == row and abs(res.scores[0] - 1.0) < 1e-5 and res.eligible == store.n
    assert np.all(np.diff(res.scores) <= 0)

    few = {"and": [{"rows": {"match": {"any": [1, 2, 3]}}}]}
    res = engine.search(q, few, 10)                              # k > eligible → 全部回傳
    assert sorted(res.rows.tolist()) == [1, 2, 3] and res.eligible == 3

    empty = {"and": [{"labels": {"match": {"value": "zz.UNKNOWN"}}}]}
    res = engine.search(q, empty, 10)
    assert len(res.rows) == 0 and res.eligible == 0

    res = engine.search(q, None, 0)
    assert len(res.rows) == 0

    unnorm = engine.search(q * 3.0, None, 5)                     # query 未 normalize 也得到 cosine
    assert np.array_equal(unnorm.rows, engine.search(q, None, 5).rows)
    assert abs(unnorm.scores[0] - 1.0) < 1e-5

    zero = engine.search(np.zeros(384, np.float32), {"and": [{"labels": {"match": {"value": "cs.CL"}}}]}, 4)
    assert zero.rows.tolist() == store.label_rows("cs.CL")[:4].tolist() and np.all(zero.scores == 0)

    with pytest.raises(ValueError):
        engine.search(q[:100], None, 5)
    with pytest.raises(ValueError):
        engine.search(q, {"and": [{"bogus": {"match": {"value": 1}}}]}, 5)


def test_ties_broken_by_row_id(monkeypatch):
    """大量同分（重複向量）跨越多個區塊時，同分依 row id 由小到大。"""
    rng = np.random.default_rng(3)
    n, d = 5000, 384
    X = rng.normal(size=(n, d)).astype(np.float32)
    dup = rng.choice(n, size=300, replace=False)
    X[dup] = X[dup[0]]
    X /= np.linalg.norm(X, axis=1, keepdims=True)

    fake = DataStore.__new__(DataStore)
    fake.n, fake.X = n, X
    fake.v1_ts = np.arange(n, dtype=np.int64)
    fake.update_date_ts = np.arange(n, dtype=np.int64)
    fake.labels_vocab, fake.label_index = [], {}
    fake._sorted = {}
    import threading
    fake._sorted_lock = threading.Lock()
    fake._payload_fd = None

    monkeypatch.setattr(exact, "BLOCK_ROWS", 333)
    monkeypatch.setattr(exact, "GATHER_CHUNK", 77)
    eng = ExactEngine(fake)
    for flt in (None, {"and": [{"rows": {"match": {"any": sorted(dup.tolist())[::3]}}}]}):
        res = eng.search(X[dup[0]], flt, 50)
        elig = np.arange(n) if flt is None else np.asarray(sorted(dup.tolist())[::3])
        expected = np.sort(np.intersect1d(elig, dup))[:50]
        assert np.array_equal(res.rows, expected)


def test_registry(store, monkeypatch):
    monkeypatch.setattr(base, "_INSTANCES", {})
    monkeypatch.setattr(base, "_FACTORIES", dict(base._FACTORIES))
    from app.backend.data import store as store_mod
    store_mod.set_store(store)
    try:
        e = base.get_engine("exact")
        assert e.name == "exact" and base.get_engine() is e
        res = e.search(store.X[0], None, 3)
        assert res.rows[0] == 0
        with pytest.raises(ValueError):
            base.get_engine("nope")

        class Dummy:
            name = "dummy"

            def search(self, query, flt, k):
                return base.SearchResult(np.empty(0, np.int64), np.empty(0, np.float32), 0, 0.0, "dummy")

        base.register_engine("dummy", Dummy)
        assert base.get_engine("dummy").name == "dummy" and "dummy" in base.available_engines()
    finally:
        store_mod.set_store(None)

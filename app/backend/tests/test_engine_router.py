"""RouterEngine（filtered ANN）：結果一定符合 filter、與 ExactEngine 的 recall、路由與註冊表。

小型資料只有 20 萬篇，把 exact_below 調低，才會走到壓縮掃描路線。
執行：python -m pytest app/backend/tests/test_engine_router.py -q
"""
import numpy as np
import pytest

from app.backend import config
from app.backend.data.store import DataStore
from app.backend.engine import base
from app.backend.engine.exact import ExactEngine
from app.backend.engine.filters import eligible_rows
from app.backend.engine.router import RouterEngine

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"

pytestmark = pytest.mark.skipif(not (SMALL_CACHE / "v1_ts.npy").exists() or
                                not (SMALL_DATA / "vectors.npy").exists(),
                                reason="需要 Dataset/arxiv_small 與 app/data_cache_small")


@pytest.fixture(scope="module")
def store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    yield s
    s.close()


@pytest.fixture(scope="module")
def router(store):
    r = RouterEngine(store, background=False, exact_below=500, rerank=1024)
    r.build()
    assert r.ready, r.info()
    return r


@pytest.fixture(scope="module")
def exact(store):
    return ExactEngine(store)


def shapes(store, rng):
    """四種 filter 形狀：無、類別、時間區間、類別 ∧ 時間。"""
    big = sorted(store.labels_vocab, key=store.label_count)[-5:]
    v = np.sort(store.v1_ts)
    out = [None]
    for _ in range(3):
        lab = str(rng.choice(big))
        a, b = np.sort(rng.integers(0, store.n, 2))
        hi = min(store.n - 1, max(int(b), int(a) + 2000))
        rng_cond = {"v1_ts": {"range": {"gte": int(v[a]), "lt": int(v[hi])}}}
        out += [{"labels": {"match": {"value": lab}}}, rng_cond,
                {"and": [rng_cond, {"labels": {"match": {"value": lab}}}]}]
    return out


def test_results_satisfy_filter_and_match_exact(store, router, exact):
    rng = np.random.default_rng(0)
    recalls, paths = [], set()
    for flt in shapes(store, rng):
        elig = eligible_rows(store, flt)
        allowed = None if elig is None else set(elig.tolist())
        for i in rng.integers(0, store.n, 12):
            for k in (10, 50):
                a = router.search(store.X[i], flt, k)
                b = exact.search(store.X[i], flt, k)
                assert a.eligible == b.eligible
                assert len(a.rows) == len(b.rows) == min(k, b.eligible)
                assert len(set(a.rows.tolist())) == len(a.rows)
                if allowed is not None:
                    assert set(a.rows.tolist()) <= allowed
                assert np.all(np.diff(a.scores) <= 1e-6)
                if len(b.rows):
                    recalls.append(len(set(a.rows.tolist()) & set(b.rows.tolist())) / len(b.rows))
                paths.add(a.engine)
    assert np.mean(recalls) >= 0.99, np.mean(recalls)
    assert "router/pca96" in paths


def test_scores_are_exact_for_returned_rows(store, router, exact):
    """精排用 ExactEngine 的同一套分數：回傳的分數等於精確分數。"""
    q = store.X[123]
    a = router.search(q, None, 10)
    s = (store.X[a.rows].astype(np.float64) @ (q / np.linalg.norm(q)).astype(np.float64)).astype(np.float32)
    np.testing.assert_allclose(a.scores, s, atol=1e-6)
    assert a.rows[0] == 123 or a.scores[0] >= s.max() - 1e-6


def test_small_filter_uses_exact_path(store, router, exact):
    flt = {"rows": {"match": {"any": list(range(0, 4000, 10))}}}
    q = store.X[77]
    a, b = router.search(q, flt, 10), exact.search(q, flt, 10)
    assert a.engine == "router/exact"
    assert a.rows.tolist() == b.rows.tolist()


def test_many_queries_match_one_by_one(store, router):
    """批次查詢只是省下重複計算：符合筆數、路線、列與分數都要和逐一查詢相同。"""
    rng = np.random.default_rng(3)
    drop = sorted(rng.choice(store.n, 3000, replace=False).tolist())
    filters = [*shapes(store, rng), {"not": {"rows": {"match": {"any": drop}}}},
               {"and": [{"labels": {"match": {"value": "cs.LG"}}}, {"not": {"rows": {"match": {"any": drop}}}}]},
               {"rows": {"match": {"any": drop[:300]}}}, {"labels": {"match": {"value": "no.such-label"}}}]
    paths = set()
    for flt in filters:
        Q = store.X[rng.integers(0, store.n, 5)]
        many = router.search_many(Q, flt, 30)
        assert len(many) == 5
        for q, a in zip(Q, many):
            b = router.search(q, flt, 30)
            assert (a.eligible, a.engine, a.rows.tolist()) == (b.eligible, b.engine, b.rows.tolist())
            np.testing.assert_array_equal(a.scores, b.scores)
            paths.add(a.engine)
    assert paths == {"router/pca96", "router/exact"}


def test_many_queries_edge_cases(store, router):
    zero = np.zeros(store.X.shape[1], np.float32)
    assert router.search_many(store.X[:0], None, 5) == []
    assert [r.rows.tolist() for r in router.search_many(np.stack([zero, zero]), None, 2)] == [[0, 1], [0, 1]]
    with pytest.raises(ValueError):
        router.search_many(np.stack([zero, zero + np.nan]), None, 5)
    building = RouterEngine(store, background=True)
    building.status = "building"
    got = building.search_many(store.X[[5, 6]], None, 5)
    assert [r.engine for r in got] == ["router/exact (building)"] * 2


def test_empty_filter_and_bad_query(store, router):
    flt = {"labels": {"match": {"value": "no.such-label"}}}
    res = router.search(store.X[0], flt, 10)
    assert res.eligible == 0 and len(res.rows) == 0
    with pytest.raises(ValueError):
        router.search(np.zeros(5, np.float32), None, 10)
    with pytest.raises(ValueError):
        router.search(np.full(store.X.shape[1], np.nan, np.float32), None, 10)
    zero = router.search(np.zeros(store.X.shape[1], np.float32), None, 3)
    assert zero.rows.tolist() == [0, 1, 2]


def test_falls_back_to_exact_while_building(store):
    r = RouterEngine(store, background=True)
    r.status = "building"                              # 模擬背景建索引尚未完成
    res = r.search(store.X[5], None, 5)
    assert res.engine == "router/exact (building)" and len(res.rows) == 5


def test_registry_has_router():
    assert "router" in base.available_engines()

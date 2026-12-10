"""時間軸服務（WP3）的單元測試：只用小型資料 Dataset/arxiv_small（2007–2010 年）。

執行：.venv/bin/python -m pytest app/backend/tests/test_timeline.py -q
"""
from collections import Counter
from datetime import datetime, timezone

import numpy as np
import pytest

from app.backend import config
from app.backend.data import store as store_mod
from app.backend.data.store import DataStore
from app.backend.engine.exact import ExactEngine
from app.backend.services import timeline as svc

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"
LABEL = "cs.CL"


@pytest.fixture(autouse=True)
def _no_openalex_db(tmp_path_factory, monkeypatch):
    """這些測試假設沒有 OpenAlex 資料；把快取目錄指到空目錄，不受本機已抓資料影響。"""
    from app.backend.openalex import store as oa_store
    monkeypatch.setattr(config, "DATA_CACHE_DIR", tmp_path_factory.mktemp("no_openalex"))
    oa_store.reset_cache()
    yield
    oa_store.reset_cache()


@pytest.fixture(scope="module")
def store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    yield s
    s.close()


@pytest.fixture(autouse=True)
def _fresh_mem_cache():
    svc._mem_cache.clear()
    yield
    svc._mem_cache.clear()


def brute_year_counts(store, label):
    """參考答案：逐筆用 Python datetime 換算 v1 年份。"""
    c = Counter()
    for r in store.label_rows(label):
        ts = int(store.v1_ts[r])
        if ts >= 0:
            c[datetime.fromtimestamp(ts, tz=timezone.utc).year] += 1
    return dict(sorted(c.items()))


def year_rows(store, label, year):
    rows = np.asarray(store.label_rows(label), dtype=np.int64)
    lo, hi = svc.year_bounds(year)
    ts = store.v1_ts[rows]
    return rows[(ts >= lo) & (ts < hi)]


# ---------------------------------------------------------------- 基本工具

def test_ts_years_and_bounds():
    ts = np.array([0, 1199145599, 1199145600, 1640995199, 1640995200])
    assert svc.ts_years(ts).tolist() == [1970, 2007, 2008, 2021, 2022]
    assert svc.year_bounds(2008) == (1199145600, 1230768000)


# ---------------------------------------------------------------- /categories

def test_categories(store):
    cats = svc.categories(store=store)
    assert len(cats) == len(store.labels_vocab)
    counts = [c["count"] for c in cats]
    assert counts == sorted(counts, reverse=True)
    assert all(c["count"] == store.label_count(c["label"]) for c in cats[:20])
    sub = svc.categories("CS.c", store=store)
    assert sub and all("cs.c" in c["label"].lower() for c in sub)
    assert any(c["label"] == LABEL for c in sub)
    assert len(svc.categories(store=store, limit=3)) == 3
    assert svc.categories("no-such-category", store=store) == []


# ---------------------------------------------------------------- 排列檢定的數學

def test_split_gaps_matches_naive():
    rng = np.random.default_rng(1)
    P = svc.unit(rng.normal(size=(60, 16))).astype(np.float32)
    M = np.zeros((25, 60), dtype=np.float32)
    for b in range(25):
        M[b, rng.choice(60, size=23, replace=False)] = 1
    got = svc.split_gaps(P, M)
    want = [svc.centroid_gap(P[m > 0], P[m == 0]) for m in M]
    np.testing.assert_allclose(got, want, atol=1e-6)


def test_permutation_null_matches_loop():
    """向量化的 null 分佈與 analysis/ 的逐次排列（np.split）在統計上一致。"""
    rng = np.random.default_rng(2)
    A = svc.unit(rng.normal(size=(40, 32)) + 0.3).astype(np.float32)
    B = svc.unit(rng.normal(size=(55, 32))).astype(np.float32)
    fast = svc.permutation_null(A, B, 1000, np.random.default_rng(3), batch=128)
    assert fast.shape == (1000,) and np.all(fast >= 0)
    pool, n1, r = np.vstack([A, B]), len(A), np.random.default_rng(4)
    slow = np.array([svc.centroid_gap(*np.split(pool[r.permutation(len(pool))], [n1])) for _ in range(1000)])
    se = np.hypot(fast.std(), slow.std()) / np.sqrt(1000)
    assert abs(fast.mean() - slow.mean()) < 5 * se


def test_shift_stats_p_value():
    rng = np.random.default_rng(5)
    e1, e2 = np.eye(24)[0], np.eye(24)[1]
    A = svc.unit(rng.normal(scale=0.3, size=(50, 24)) + e1).astype(np.float32)
    B = svc.unit(rng.normal(scale=0.3, size=(50, 24)) + e2).astype(np.float32)
    s = svc.shift_stats(A, B, 999, np.random.default_rng(6))
    assert s["p"] == pytest.approx(1 / 1000)                 # 明顯轉向：null 全部小於 obs
    assert s["ratio"] > 3
    C = svc.unit(rng.normal(scale=0.3, size=(50, 24)) + e1).astype(np.float32)
    s2 = svc.shift_stats(A, C, 999, np.random.default_rng(7))
    assert s2["p"] > 0.01                                      # 同分佈：不顯著
    # p 正是 (1 + #null >= obs) / (B + 1)
    null = svc.permutation_null(A, C, 999, np.random.default_rng(7))
    obs = svc.centroid_gap(A, C)
    assert s2["p"] == pytest.approx((1 + np.sum(null >= obs)) / 1000, abs=1e-6)
    assert s2["null"] == pytest.approx(null.mean(), abs=1e-6)
    assert s2["ratio"] == pytest.approx(obs / null.mean(), abs=1e-3)


# ---------------------------------------------------------------- /timeline

def test_timeline_counts_and_shift(store, tmp_path):
    out = svc.timeline("category", LABEL, store=store, cache_dir=tmp_path)
    counts = {y["year"]: y["count"] for y in out["years"]}
    assert counts == brute_year_counts(store, LABEL)
    assert out["entity"]["count"] == store.label_count(LABEL)
    assert out["entity"]["n_perm"] == svc.N_PERM and out["entity"]["source"] == "live"

    eligible = [y for y in sorted(counts) if counts[y] >= svc.MIN_PER_YEAR]
    for i, y in enumerate(out["years"]):
        if y["year"] not in eligible or y["year"] == eligible[0]:
            assert y["shift"] is None
            continue
        s, prev = y["shift"], eligible[eligible.index(y["year"]) - 1]
        assert s["prev_year"] == prev
        obs = svc.centroid_gap(store.X[year_rows(store, LABEL, prev)], store.X[year_rows(store, LABEL, y["year"])])
        assert s["obs"] == pytest.approx(obs, abs=1e-6)
        assert s["null"] > 0 and s["ratio"] == pytest.approx(s["obs"] / s["null"], rel=1e-2)
        assert 1 / (svc.N_PERM + 1) <= s["p"] <= 1
        assert round(s["p"] * (svc.N_PERM + 1)) == pytest.approx(s["p"] * (svc.N_PERM + 1), abs=1e-3)
        assert y["incomplete"] is False


def test_timeline_skips_small_years(store, tmp_path):
    """篇數不足的年份沒有 shift，下一個合格年份的 prev_year 跳過它。"""
    for c in svc.categories(store=store):
        counts = brute_year_counts(store, c["label"])
        ys = sorted(counts)
        for a, b, d in zip(ys, ys[1:], ys[2:]):
            if counts[b] < min(counts[a], counts[d]) and counts[b] >= 2:
                min_n = counts[b] + 1
                out = svc.timeline("category", c["label"], store=store, cache_dir=tmp_path,
                                   n_perm=50, min_n=min_n)
                by = {y["year"]: y for y in out["years"]}
                assert by[b]["shift"] is None
                assert by[d]["shift"]["prev_year"] == a
                return
    pytest.skip("小型資料中找不到中間年份較少的類別")


def test_timeline_cache_and_determinism(store, tmp_path):
    a = svc.timeline("category", LABEL, store=store, cache_dir=tmp_path, n_perm=200)
    files = list(tmp_path.glob("category_cs.CL_*.json"))
    assert len(files) == 1
    svc._mem_cache.clear()
    b = svc.timeline("category", LABEL, store=store, cache_dir=tmp_path, n_perm=200)
    assert b["entity"]["source"] == "cache" and b["years"] == a["years"]
    c = svc.timeline("category", LABEL, store=store, cache_dir=tmp_path, n_perm=200)  # 記憶體快取
    assert c["entity"]["source"] == "cache"
    # 不用快取重算：同一個種子得到完全相同的結果
    d = svc.timeline("category", LABEL, store=store, cache_dir=tmp_path, n_perm=200, use_cache=False)
    assert d["entity"]["source"] == "live" and d["years"] == a["years"]
    # 參數改變 → 簽章不同 → 重算並覆寫
    svc._mem_cache.clear()
    e = svc.timeline("category", LABEL, store=store, cache_dir=tmp_path, n_perm=100)
    assert e["entity"]["source"] == "live" and e["entity"]["n_perm"] == 100
    # 壞掉的快取檔 → 重算，不丟例外
    files[0].write_text("{not json", encoding="utf-8")
    svc._mem_cache.clear()
    f = svc.timeline("category", LABEL, store=store, cache_dir=tmp_path, n_perm=200)
    assert f["entity"]["source"] == "live" and f["years"] == a["years"]


def test_timeline_incomplete_flag(store, tmp_path, monkeypatch):
    assert 2022 in svc.INCOMPLETE_YEARS
    monkeypatch.setattr(svc, "INCOMPLETE_YEARS", frozenset({2010}))
    out = svc.timeline("category", LABEL, store=store, cache_dir=tmp_path, n_perm=20)
    assert {y["year"]: y["incomplete"] for y in out["years"]} == {
        y: y == 2010 for y in brute_year_counts(store, LABEL)}


def test_timeline_errors(store, tmp_path):
    with pytest.raises(svc.EntityNotFound):
        svc.timeline("category", "no.such", store=store, cache_dir=tmp_path)
    with pytest.raises(ValueError):
        svc.timeline("galaxy", LABEL, store=store, cache_dir=tmp_path)


# ---------------------------------------------------------------- /timeline/representatives

def test_representatives_semantic(store):
    year = 2009
    yr = year_rows(store, LABEL, year)
    out = svc.representatives("category", LABEL, year, k=5, n_candidates=20, store=store,
                              engine=ExactEngine(store), rank_by="similarity")
    q = out["query"]
    assert q["vector"] == f"centroid {LABEL} {year}" and q["k"] == 20 and q["engine"] == "exact"
    assert q["eligible"] == len(yr) == out["year_count"] and q["source"] == "live"
    assert q["filter"]["and"][0] == {"labels": {"match": {"value": LABEL}}}

    c = svc.unit(store.X[yr].astype(np.float64).mean(axis=0))
    sims = store.X[yr].astype(np.float64) @ c
    want = yr[np.lexsort((yr, -sims))][:5]
    got = [p["row"] for p in out["results"]]
    assert got == want.tolist()
    assert [p["semantic_rank"] for p in out["results"]] == [1, 2, 3, 4, 5]
    lo, hi = svc.year_bounds(year)
    for p in out["results"]:
        assert LABEL in p["labels"] and lo <= p["v1_ts"] < hi
        assert "abstract" not in p and "importance" in p
    assert out["importance_coverage"] == 0.0                 # 小型資料沒有 OpenAlex 表


def test_representatives_rerank(store, monkeypatch):
    """有重要程度時依 percentile 重排；缺的排最後；coverage 是候選中有 percentile 的比例。"""
    base = svc.representatives("category", LABEL, 2009, k=10, n_candidates=10, store=store,
                               engine=ExactEngine(store), rank_by="similarity")
    sem = [p["row"] for p in base["results"]]
    pct = {sem[1]: 0.9, sem[4]: 0.95, sem[6]: 0.9, sem[8]: 0.2}

    def fake_importance(rows):
        return {r: {"cited_by_count": 1, "percentile": pct[r], "openalex_percentile": None, "source": "openalex"}
                for r in rows if r in pct}
    monkeypatch.setattr(store_mod, "_importance", fake_importance)
    out = svc.representatives("category", LABEL, 2009, k=6, n_candidates=10, store=store,
                              engine=ExactEngine(store))
    got = [p["row"] for p in out["results"]]
    assert got == [sem[4], sem[1], sem[6], sem[8], sem[0], sem[2]]
    assert [p["semantic_rank"] for p in out["results"]] == [5, 2, 7, 9, 1, 3]
    assert out["importance_coverage"] == pytest.approx(0.4)
    assert out["rank_by"] == "importance"


def test_rerank_pure():
    items = [{"row": i, "similarity": s, "semantic_rank": i + 1, "importance": {"percentile": p}}
             for i, (s, p) in enumerate([(0.9, None), (0.8, 0.5), (0.7, 0.5), (0.6, 0.99), (0.5, None)])]
    assert [d["row"] for d in svc.rerank_by_importance(items)] == [3, 1, 2, 0, 4]


def test_representatives_errors(store):
    with pytest.raises(svc.EntityNotFound):
        svc.representatives("category", LABEL, 1995, store=store, engine=ExactEngine(store))
    with pytest.raises(svc.EntityNotFound):
        svc.representatives("category", "no.such", 2009, store=store, engine=ExactEngine(store))
    with pytest.raises(ValueError):
        svc.representatives("category", LABEL, 2009, store=store, engine=ExactEngine(store), rank_by="x")
    out = svc.representatives("category", LABEL, 2009, k=8, n_candidates=3, store=store,
                              engine=ExactEngine(store))
    assert len(out["results"]) == 8 and out["query"]["k"] == 8   # n_candidates 至少為 k

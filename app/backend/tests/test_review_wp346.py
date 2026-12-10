"""非作者審查（WP3 時間軸、WP4 縱向查詢、WP6 LLM）補的對抗性測試：只用小型資料 Dataset/arxiv_small。

重點：年份邊界（1/1 00:00:00 UTC 的前後一秒）、缺值、快取不可被呼叫端改壞、
注入 store 時不可默默改用全域單例（會載入全量資料）、LLM 引用編號的範圍寫法、
shift 前後兩組重疊、LLM 測試不可連網路且不可外洩 key。

執行：.venv/bin/python -m pytest app/backend/tests/test_review_wp346.py -q
"""
import json
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend import config
from app.backend.api import llm as llm_api
from app.backend.data import store as store_mod
from app.backend.data.store import DataStore, get_store
from app.backend.engine import base as engine_base
from app.backend.engine.exact import ExactEngine
from app.backend.engine.filters import eligible_rows
from app.backend.llm import tasks
from app.backend.llm.service import LLMService, get_service
from app.backend.services import timeline as tl
from app.backend.services import vertical as vt

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"
LABEL = "cs.CL"
FAKE_KEY = "sk-ant-review-fake-key-0123456789"

pytestmark = pytest.mark.skipif(not (SMALL_CACHE / "v1_ts.npy").exists() or
                                not (SMALL_DATA / "vectors.npy").exists(),
                                reason="small dataset not prepared")


@pytest.fixture(scope="module")
def store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    yield s
    s.close()


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    """每個測試：OpenAlex／LLM 快取指向空的暫存目錄、時間軸記憶體快取清空、
    全域單例被呼叫就失敗（避免默默載入全量資料）、真的 anthropic client 不可被建立。"""
    from app.backend.openalex import store as oa_store
    import anthropic
    d = tmp_path / "cache"
    d.mkdir()
    monkeypatch.setattr(config, "DATA_CACHE_DIR", d)
    monkeypatch.setattr(config, "DEMO_OFFLINE", False)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", FAKE_KEY)
    oa_store.reset_cache()
    tl._mem_cache.clear()

    def no_global_store():
        raise AssertionError("global get_store() must not be used when a store is injected")
    monkeypatch.setattr(store_mod, "get_store", no_global_store)
    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: pytest.fail("real client created"))
    saved = dict(engine_base._INSTANCES)
    engine_base._INSTANCES.clear()
    yield d
    engine_base._INSTANCES.clear()
    engine_base._INSTANCES.update(saved)
    tl._mem_cache.clear()
    oa_store.reset_cache()


class TsStore(DataStore):
    """小型資料的副本：向量與基底共用，v1_ts 可改寫（各自的 sorted_index）。"""

    def __init__(self, base: DataStore, v1: dict):
        super().__init__(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE, load_vectors=False)
        self.X = base.X
        for r, t in v1.items():
            self.v1_ts[r] = t


# ====================================================================== WP3 時間軸

def test_year_boundary_seconds_consistent(store, tmp_path):
    """1/1 00:00:00 UTC 屬於新的一年；前一秒屬於舊的一年；逐年篇數、重心與 representatives 的 filter 一致。"""
    rows = [int(r) for r in store.label_rows(LABEL)[:6]]
    lo09, hi09 = tl.year_bounds(2009)
    synth = TsStore(store, {rows[0]: lo09, rows[1]: lo09 - 1, rows[2]: hi09 - 1, rows[3]: hi09, rows[4]: -1})
    eng = ExactEngine(synth)
    out = tl.timeline("category", LABEL, store=synth, n_perm=20, cache_dir=tmp_path, use_cache=False)
    counts = {y["year"]: y["count"] for y in out["years"]}
    assert out["entity"]["dated"] == out["entity"]["count"] - int(np.count_nonzero(
        synth.v1_ts[synth.label_rows(LABEL)] < 0))
    for year in counts:
        r = tl.representatives("category", LABEL, year, k=1, n_candidates=1, store=synth, engine=eng)
        assert r["query"]["eligible"] == counts[year] == r["year_count"], year
        elig = set(eligible_rows(synth, r["query"]["filter"]).tolist())
        assert rows[4] not in elig                              # 缺值不屬於任何一年
        if year == 2009:
            assert {rows[0], rows[2]} <= elig and not {rows[1], rows[3]} & elig
        if year == 2008:
            assert rows[1] in elig
        if year == 2010:
            assert rows[3] in elig


def test_timeline_cache_not_corrupted_by_caller(store, tmp_path):
    """呼叫端改回傳的巢狀 shift dict，不可改到記憶體快取。"""
    a = tl.timeline("category", LABEL, store=store, n_perm=20, cache_dir=tmp_path)
    y = next(y for y in a["years"] if y["shift"] is not None)
    orig = y["shift"]["obs"]
    y["shift"]["obs"] = 999.0
    y["count"] = -5
    b = tl.timeline("category", LABEL, store=store, n_perm=20, cache_dir=tmp_path)
    assert b["entity"]["source"] == "cache"
    yb = next(z for z in b["years"] if z["year"] == y["year"])
    assert yb["shift"]["obs"] == orig and yb["count"] > 0


def test_permutation_null_independent_of_batch():
    """分批大小不影響結果（同一個亂數流，只差 float32 矩陣乘的捨入）：之後若要調 PERM_BATCH，舊快取仍然有效。"""
    rng = np.random.default_rng(0)
    A = rng.standard_normal((37, 8)).astype(np.float32)
    B = rng.standard_normal((29, 8)).astype(np.float32)
    ref = tl.permutation_null(A, B, 100, np.random.default_rng(5), batch=250)
    for b in (1, 7, 33, 100):
        got = tl.permutation_null(A, B, 100, np.random.default_rng(5), batch=b)
        np.testing.assert_allclose(got, ref, rtol=0, atol=1e-6)   # 只差 float32 矩陣乘的捨入


def test_shift_contract_shape(store, tmp_path):
    out = tl.timeline("category", LABEL, store=store, n_perm=20, cache_dir=tmp_path, use_cache=False)
    json.dumps(out)                                             # 可序列化（沒有 numpy 型別、NaN）
    for y in out["years"]:
        assert set(y) == {"year", "count", "shift", "incomplete"}
        assert isinstance(y["year"], int) and isinstance(y["count"], int)
        if y["shift"] is not None:
            assert {"obs", "null", "ratio", "p", "prev_year"} <= set(y["shift"])
            assert y["shift"]["prev_year"] < y["year"]
            assert 0 < y["shift"]["p"] <= 1


# ====================================================================== WP4 縱向查詢

def test_vertical_injected_store_with_engine_name(store):
    """vertical(store=小型資料) 用預設 engine="exact" 時，引擎要用注入的 store，不可改用全域單例。"""
    seed = int(store.label_rows(LABEL)[50])
    out = vt.vertical(seed, k=5, store=store)                  # engine 用預設名稱
    ref = vt.vertical(seed, k=5, store=store, engine=ExactEngine(store))
    for d in ("before", "after"):
        assert [p["row"] for p in out[d]["results"]] == [p["row"] for p in ref[d]["results"]]
    assert vt.check_result_invariants(store, out) == []


def test_vertical_seed_without_label_category_scope(store):
    j = np.flatnonzero(store.first_label < 0)
    if len(j) == 0:
        pytest.skip("no unlabeled rows in small data")
    with pytest.raises(ValueError):
        vt.vertical(int(j[0]), scope="category", store=store, engine=ExactEngine(store))


def test_vertical_unknown_engine_is_value_error(store):
    with pytest.raises(ValueError):
        vt.vertical(0, store=store, engine="no-such-engine")


# ====================================================================== WP6 LLM

def resp(obj):
    return SimpleNamespace(content=[SimpleNamespace(type="text", text=json.dumps(obj))], stop_reason="end_turn",
                           usage=SimpleNamespace(input_tokens=1, output_tokens=1, cache_creation_input_tokens=0,
                                                 cache_read_input_tokens=0), _request_id="req_x")


class FakeClient:
    def __init__(self, *responses):
        self.queue = list(responses)
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        r = self.queue.pop(0)
        return r(kw) if callable(r) else r


def make_app(store, service):
    app = FastAPI()
    app.include_router(llm_api.router, prefix="/api")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_service] = lambda: service
    return TestClient(app)


def test_markers_ranges_expanded_and_renumbered():
    assert tasks.find_markers("See [2-4] and [6–7], also [9].") == [2, 3, 4, 6, 7, 9]
    out = tasks.renumber_markers("See [2-4] and [9].", {2: 1, 3: 2, 4: 3})
    assert out == "See [1, 2, 3] and."
    # 超大範圍不可展開成巨大清單（記憶體）；當成不合法編號
    assert len(tasks.find_markers("[1-100000000]")) <= tasks.MAX_MARKER_RANGE + 1


def test_related_work_range_marker_mapped(tmp_path, store):
    rows = [int(r) for r in store.label_rows(LABEL)[:5]]
    seed, sel = rows[0], rows[1:]
    fake = FakeClient(resp({"text": "Prior work [3-5] builds on [2]."}))
    svc = LLMService(client=fake, cache_dir=tmp_path, model="m")
    out = tasks.related_work(svc, store, seed, sel)
    assert len(fake.calls) == 1
    assert out["paragraph"] == "Prior work [1, 2, 3] builds on [4]."
    assert [r["row"] for r in out["references"]] == [sel[1], sel[2], sel[3], sel[0]]


def test_shift_rows_fully_overlapping_prev_is_422(tmp_path, store):
    rows = [int(r) for r in store.label_rows(LABEL)[:4]]
    fake = FakeClient()
    api = make_app(store, LLMService(client=fake, cache_dir=tmp_path, model="m"))
    r = api.post("/api/llm/shift", json={"entity_id": LABEL, "year": 2009, "prev_rows": rows, "rows": rows[:2]})
    assert r.status_code == 422 and fake.calls == []


def test_llm_secret_not_written(tmp_path, store):
    rows = [int(r) for r in store.label_rows(LABEL)[:3]]
    fake = FakeClient(lambda kw: resp({"results": [{"paper": 1, "relation": "same_problem", "reason": "x"},
                                                   {"paper": 2, "relation": "lexical_only", "reason": "y"}]}))
    svc = LLMService(client=fake, cache_dir=tmp_path, model="m")
    tasks.relations(svc, store, rows[0], rows[1:])
    for kw in fake.calls:
        assert FAKE_KEY not in json.dumps(kw, default=str)
    files = [f for f in tmp_path.rglob("*") if f.is_file()]
    assert any(f.name == "llm_usage.jsonl" for f in files)
    for f in files:
        assert FAKE_KEY.encode() not in f.read_bytes(), f.name


def test_llm_no_client_offline_no_network(tmp_path, store, monkeypatch):
    """離線且未命中：503，不建立 client（autouse 已讓建立真 client 直接失敗），也不建立快取檔。"""
    rows = [int(r) for r in store.label_rows(LABEL)[:3]]
    api = make_app(store, LLMService(client=None, cache_dir=tmp_path, model="m"))
    monkeypatch.setattr(config, "DEMO_OFFLINE", True)
    r = api.post("/api/llm/relations", json={"seed_row": rows[0], "rows": rows[1:]})
    assert r.status_code == 503 and r.json() == {"detail": "llm_unavailable"}
    assert not (tmp_path / "llm_cache.sqlite").exists()


def test_format_citation_strips_affiliations():
    p = {"v1": "2013-01-16", "title": "T.", "arxiv_id": "1301.0001"}
    assert tasks.format_citation({**p, "authors": "J. Doe (1), R. Roe (2) ((1) Univ X, (2) Univ Y)"}) \
        == "Doe and Roe (2013). T. arXiv:1301.0001."
    assert tasks.format_citation({**p, "authors": "A. Smith (MIT)"}).startswith("Smith (2013)")
    assert tasks.format_citation({**p, "authors": "", "v1": None}).startswith("Anonymous (n.d.)")

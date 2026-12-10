"""DataStore 與 /health、/papers 端點的測試（只用小型資料 Dataset/arxiv_small）。

執行：.venv/bin/python -m pytest app/backend/tests/test_data_store.py -q
"""
import json
import sys
import types

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend import config
from app.backend.data import store as store_mod
from app.backend.data.store import DataStore, clean_text, ts_to_date

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"


@pytest.fixture(scope="module")
def small_store():
    """小型資料的 DataStore（自有 fixture，不依賴 conftest）。"""
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    yield s
    s.close()


@pytest.fixture
def no_openalex(monkeypatch):
    """讓 `app.backend.openalex.store` import 失敗（模擬 WP5 尚未完成）。"""
    monkeypatch.setitem(sys.modules, "app.backend.openalex.store", None)


def test_shapes_and_normalization(small_store):
    s = small_store
    assert s.n == 200_000
    assert s.X.shape == (s.n, 384) and s.X.dtype == np.float32 and s.X.flags.c_contiguous
    norms = np.linalg.norm(s.X, axis=1)
    assert np.allclose(norms[norms > 0], 1.0, atol=1e-5)
    assert len(s.arxiv_ids) == s.n and len(s.line_offsets) == s.n
    assert s.v1_ts.dtype == np.int64 and s.first_label.dtype == np.int16


def test_l2_normalize_chunks_and_zero_rows():
    X = np.random.default_rng(0).normal(size=(1000, 8)).astype(np.float32)
    X[7] = 0
    ref = X / np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-30)
    store_mod.l2_normalize_inplace(X, chunk=64)
    assert np.allclose(X, ref, atol=1e-6)
    assert np.all(X[7] == 0) and not np.isnan(X).any()


def test_label_rows(small_store):
    s = small_store
    rows = s.label_rows("cs.CL")
    assert rows.dtype == np.int32 and len(rows) > 0 and np.all(np.diff(rows) > 0)
    assert s.label_count("cs.CL") == len(rows)
    for r in rows[:: max(1, len(rows) // 20)]:
        assert "cs.CL" in s.payload(int(r))["labels"]
    empty = s.label_rows("no.such.label")
    assert empty.dtype == np.int32 and len(empty) == 0


def test_payload_matches_file_lines(small_store):
    """line_offsets 讀到的行 == 依序讀檔的第 row 行（含第一筆與最後一筆）。"""
    s = small_store
    wanted = {0, 1, 12345, 99_999, s.n - 1}
    with open(SMALL_DATA / "payloads.jsonl", "rb") as f:
        for row, line in enumerate(f):
            if row in wanted:
                assert s.payload(row) == json.loads(line)
    with pytest.raises(IndexError):
        s.payload(s.n)
    with pytest.raises(IndexError):
        s.payload(-1)


def test_paper_fields(small_store, no_openalex):
    s = small_store
    p = s.paper(0)
    raw = s.payload(0)
    assert p["row"] == 0
    assert p["arxiv_id"] == "0704.0001"
    assert p["title"] == " ".join(raw["title"].split()) and "\n" not in p["title"]
    assert p["abstract"] == " ".join(raw["abstract"].split())
    assert p["authors"] == " ".join(raw["authors"].split())
    assert p["labels"] == raw["labels"]
    assert p["v1_ts"] == int(s.v1_ts[0]) and p["v1"] == "2007-04-02"
    assert p["doi"] == "10.1103/PhysRevD.76.013009"
    assert p["importance"]["source"] == "none"
    assert "abstract" not in s.paper(0, abstract=False)
    json.dumps(p)                                     # 全部是 JSON 可序列化的原生型別


def test_papers_keeps_order_and_uses_importance(small_store, monkeypatch):
    fake = types.ModuleType("app.backend.openalex.store")
    calls = []

    def importance(rows):
        calls.append(list(rows))
        return {5: {"cited_by_count": 10, "percentile": 0.5, "openalex_percentile": 0.9, "source": "openalex"}}

    fake.importance = importance
    monkeypatch.setitem(sys.modules, "app.backend.openalex.store", fake)
    out = small_store.papers([9, 5, 3], abstract=False)
    assert [p["row"] for p in out] == [9, 5, 3]
    assert calls == [[9, 5, 3]]                       # 一次批次查詢
    assert out[1]["importance"]["source"] == "openalex" and out[1]["importance"]["cited_by_count"] == 10
    assert out[0]["importance"]["source"] == "none"


def test_importance_errors_are_tolerated(small_store, monkeypatch):
    fake = types.ModuleType("app.backend.openalex.store")

    def importance(rows):
        raise RuntimeError("db locked")

    fake.importance = importance
    monkeypatch.setitem(sys.modules, "app.backend.openalex.store", fake)
    assert small_store.paper(1)["importance"]["source"] == "none"


def test_helpers():
    assert clean_text("a\n  b\tc ") == "a b c" and clean_text(None) == ""
    assert ts_to_date(-1) is None and ts_to_date(0) == "1970-01-01"


def test_get_store_singleton(monkeypatch, small_store):
    monkeypatch.setattr(config, "ARXIV_DATA_DIR", SMALL_DATA)
    monkeypatch.setattr(config, "DATA_CACHE_DIR", SMALL_CACHE)
    store_mod.set_store(None)
    try:
        monkeypatch.setattr(store_mod, "DataStore", lambda: small_store)
        a = store_mod.get_store()
        assert a is small_store and store_mod.get_store() is a and store_mod.is_loaded()
    finally:
        store_mod.set_store(None)


def test_api_health_and_paper(small_store, no_openalex):
    from app.backend.api import core

    app = FastAPI()
    app.include_router(core.router, prefix="/api")
    store_mod.set_store(small_store)
    try:
        c = TestClient(app)
        h = c.get("/api/health").json()
        assert h["status"] == "ok" and h["n"] == 200_000 and h["engine"] == "exact"
        assert isinstance(h["offline"], bool)
        p = c.get("/api/papers/0").json()
        assert p["arxiv_id"] == "0704.0001" and "abstract" in p and p["importance"]["source"] == "none"
        assert c.get(f"/api/papers/{small_store.n}").status_code == 404
        assert c.get("/api/papers/-1").status_code == 404
        assert c.get("/api/papers/abc").status_code == 422
    finally:
        store_mod.set_store(None)

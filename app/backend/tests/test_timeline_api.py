"""時間軸端點（WP3；batch2 加 /timeline/compare）的 API 測試：只掛 timeline router，資料用小型 Dataset/arxiv_small。

執行：.venv/bin/python -m pytest app/backend/tests/test_timeline_api.py -q
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend import config
from app.backend.api import timeline as api_timeline
from app.backend.data import store as store_mod
from app.backend.data.store import DataStore
from app.backend.engine import base as engine_base
from app.backend.services import terms as terms_svc
from app.backend.services import timeline as svc

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"


@pytest.fixture(autouse=True)
def _no_openalex_db(tmp_path_factory, monkeypatch):
    """這些測試假設沒有 OpenAlex 資料；把快取目錄指到空目錄，不受本機已抓資料影響。"""
    from app.backend.openalex import store as oa_store
    monkeypatch.setattr(config, "DATA_CACHE_DIR", tmp_path_factory.mktemp("no_openalex"))
    oa_store.reset_cache()
    yield
    oa_store.reset_cache()


@pytest.fixture(scope="module")
def small_store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    yield s
    s.close()


@pytest.fixture
def client(small_store, tmp_path, monkeypatch):
    """單例換成小型資料；時間軸快取寫到 tmp_path；結束後還原單例與引擎實例。"""
    store_mod.set_store(small_store)
    engine_base._INSTANCES.pop("exact", None)
    monkeypatch.setattr(svc, "_cache_dir", lambda store, cache_dir: tmp_path)
    svc._mem_cache.clear()
    terms_svc.reset_cache()
    app = FastAPI()
    app.include_router(api_timeline.router, prefix="/api")
    yield TestClient(app)
    svc._mem_cache.clear()
    terms_svc.reset_cache()
    engine_base._INSTANCES.pop("exact", None)
    store_mod.set_store(None)


def test_categories(client):
    r = client.get("/api/categories", params={"q": "cs.", "limit": 5})
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 5 and all(set(d) == {"label", "count"} for d in data)
    assert [d["count"] for d in data] == sorted((d["count"] for d in data), reverse=True)


def test_timeline(client, tmp_path):
    r = client.get("/api/timeline", params={"entity_type": "category", "entity_id": "cs.CL"})
    assert r.status_code == 200
    body = r.json()
    assert body["entity"]["id"] == "cs.CL"
    assert [y["year"] for y in body["years"]] == [2007, 2008, 2009, 2010]
    for y in body["years"]:
        assert set(y) == {"year", "count", "shift", "incomplete"}
        if y["shift"] is not None:
            assert {"obs", "null", "ratio", "p", "prev_year", "level", "terms"} <= set(y["shift"])
            assert y["shift"]["level"] in ("major", "moderate", "stable")
            assert set(y["shift"]["terms"]) == {"down", "up"}
    assert body["eras"] and set(body["eras"][0]) >= {"from", "to", "label", "vs_prev"}
    assert body["eras"][0]["from"] == 2007 and body["eras"][-1]["to"] == 2010
    assert list(tmp_path.glob("category_cs.CL_*.json")) and list(tmp_path.glob("terms_category_cs.CL_*.json"))
    r2 = client.get("/api/timeline", params={"entity_id": "cs.CL"})
    assert r2.json()["entity"]["source"] == "cache" and r2.json()["years"] == body["years"]
    assert r2.json()["eras"] == body["eras"]


def test_timeline_errors(client):
    assert client.get("/api/timeline", params={"entity_id": "no.such"}).status_code == 404
    assert client.get("/api/timeline", params={"entity_type": "x", "entity_id": "cs.CL"}).status_code == 400
    assert client.get("/api/timeline").status_code == 422


def test_compare(client):
    params = {"entity_type": "category", "entity_id": "hep-ph", "a_from": 2007, "a_to": 2008,
              "b_from": 2009, "b_to": 2010}
    r = client.get("/api/timeline/compare", params=params)
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"a", "b", "terms"}
    assert body["a"]["from"] == 2007 and body["a"]["to"] == 2008 and body["a"]["count"] > 20
    assert body["b"]["from"] == 2009 and body["b"]["to"] == 2010 and body["b"]["count"] > 20
    assert set(body["terms"]) == {"down", "up"}
    assert 0 < len(body["terms"]["up"]) <= 5 and 0 < len(body["terms"]["down"]) <= 5
    no_type = {k: v for k, v in params.items() if k != "entity_type"}   # entity_type 預設 category
    assert client.get("/api/timeline/compare", params=no_type).json() == body


def test_compare_errors(client):
    base = {"entity_id": "hep-ph", "a_from": 2007, "a_to": 2008, "b_from": 2009, "b_to": 2010}
    get = lambda **kw: client.get("/api/timeline/compare", params={**base, **kw}).status_code
    assert get(a_to=2009) == 400                              # a_to 必須小於 b_from
    assert get(a_from=2009, a_to=2008) == 400                 # from > to
    assert get(entity_id="cs.CL", b_from=2011, b_to=2012) == 400   # b 段不足 20 篇
    assert get(entity_id="no.such") == 404
    assert get(entity_type="x") == 400
    assert client.get("/api/timeline/compare", params={"entity_id": "hep-ph", "a_from": 2007}).status_code == 422


def test_representatives(client):
    params = {"entity_type": "category", "entity_id": "cs.CL", "year": 2009, "k": 5, "n_candidates": 20}
    r = client.get("/api/timeline/representatives", params=params)
    assert r.status_code == 200
    body = r.json()
    assert set(body["query"]) == {"vector", "filter", "eligible", "k", "engine", "latency_ms", "source"}
    assert body["query"]["k"] == 20 and len(body["results"]) == 5
    assert 0.0 <= body["importance_coverage"] <= 1.0
    for p in body["results"]:
        assert {"row", "arxiv_id", "title", "labels", "v1", "importance", "similarity", "semantic_rank"} <= set(p)
    sims = [p["similarity"] for p in body["results"]]
    assert sims == sorted(sims, reverse=True)                 # 沒有 OpenAlex 時就是語意排序


def test_representatives_errors(client):
    base = {"entity_type": "category", "entity_id": "cs.CL"}
    assert client.get("/api/timeline/representatives", params={**base, "year": 1995}).status_code == 404
    assert client.get("/api/timeline/representatives",
                      params={**base, "year": 2009, "k": 0}).status_code == 422
    assert client.get("/api/timeline/representatives",
                      params={**base, "year": 2009, "rank_by": "bad"}).status_code == 422
    assert client.get("/api/timeline/representatives",
                      params={**base, "year": 2009, "engine": "nope"}).status_code == 400


def test_timeline_text_param(client):
    assert client.get("/api/timeline", params={"entity_id": "nucl-ex", "text": "bogus"}).status_code == 422
    r = client.get("/api/timeline", params={"entity_id": "nucl-ex", "text": "title_abstract"})
    assert r.status_code == 200 and r.json()["entity"]["abstract_status"] == "ready"
    base = {"entity_id": "nucl-ex", "a_from": 2007, "a_to": 2008, "b_from": 2009, "b_to": 2010}
    r = client.get("/api/timeline/compare", params={**base, "text": "title_abstract"})
    assert r.status_code == 200 and {"terms", "terms_title", "abstract_terms", "text"} <= set(r.json())


def test_compare_text_missing_table_409(client, monkeypatch):
    monkeypatch.setattr(terms_svc, "ABSTRACT_LIVE_MAX", 0)
    base = {"entity_id": "nucl-ex", "a_from": 2007, "a_to": 2008, "b_from": 2009, "b_to": 2010}
    r = client.get("/api/timeline/compare", params={**base, "text": "title_abstract"})
    assert r.status_code == 409 and r.json()["detail"] == "abstract_terms_missing"
    r = client.get("/api/timeline", params={"entity_id": "nucl-ex", "text": "title_abstract"})
    assert r.status_code == 200 and r.json()["entity"]["abstract_status"] == "missing"

"""作者索引、作者端點、作者時間軸與同作者範圍。

用小型 Dataset/arxiv_small（向量與類別）加上測試自己指定的作者名單；OpenAlex 資料用臨時 SQLite。
執行：.venv/bin/python -m pytest app/backend/tests/test_authors.py -q
"""
import json

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend import config
from app.backend.api import authors as api_authors
from app.backend.api import timeline as api_timeline
from app.backend.api import vertical as api_vertical
from app.backend.data import authors as au
from app.backend.data import store as store_mod
from app.backend.data.store import DataStore
from app.backend.engine import base as engine_base
from app.backend.engine.filters import eligible_rows
from app.backend.openalex import common
from app.backend.openalex import store as oa_store
from app.backend.scripts.build_author_index import collect
from app.backend.services import terms as terms_svc
from app.backend.services import timeline as svc
from app.backend.services import vertical as vsvc

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"
ADA, BOB, ZED, SOLO = 101, 202, 303, 404


@pytest.fixture(scope="module")
def small_store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    rows = np.asarray(s.label_rows("cs.CL"), dtype=np.int64)
    years = svc.ts_years(s.v1_ts[rows])
    ada = np.concatenate([rows[years == y][:12] for y in np.unique(years)])      # 每年最多 12 篇
    bob = rows[:4]
    pairs = [(ADA, r) for r in ada] + [(BOB, r) for r in bob] + [(BOB, bob[0])] + [(ZED, r) for r in rows[:6]] \
        + [(SOLO, rows[0])]
    s.author_index = au.AuthorIndex(au.build_arrays(pairs, {ADA: "Ada Müller", BOB: "Bob  Miller-Łu", ZED: "Ada B. Stone",
                                                            SOLO: "Solo Person"}))
    s.ada_rows = np.unique(ada)
    yield s
    s.close()


@pytest.fixture
def client(small_store, tmp_path, monkeypatch):
    store_mod.set_store(small_store)
    engine_base._INSTANCES.pop("exact", None)
    monkeypatch.setattr(svc, "_cache_dir", lambda store, cache_dir: tmp_path)
    monkeypatch.setattr(config, "DATA_CACHE_DIR", tmp_path)
    oa_store.reset_cache()
    svc._mem_cache.clear()
    terms_svc.reset_cache()
    app = FastAPI()
    for m in (api_authors, api_timeline, api_vertical):
        app.include_router(m.router, prefix="/api")
    yield TestClient(app)
    svc._mem_cache.clear()
    terms_svc.reset_cache()
    engine_base._INSTANCES.pop("exact", None)
    oa_store.reset_cache()
    store_mod.set_store(None)


# ---------------------------------------------------------------- 索引

def test_name_tokens():
    assert au.name_tokens("José Á. García-Peña") == ["jose", "a", "garcia", "pena"]
    assert au.name_tokens("Łukasz Kaiser") == ["lukasz", "kaiser"]
    assert au.name_tokens(None) == []


def test_index_counts_and_order(small_store):
    idx = small_store.author_index
    assert len(idx) == 3                                       # 只有一篇的作者不收
    assert [int(i) for i in idx.ids] == [ADA, ZED, BOB]        # 篇數多的在前
    assert np.array_equal(idx.rows_of("A101"), small_store.ada_rows)
    assert idx.count(idx.position("A202")) == 4                # 同一篇重複列名只算一次
    assert len(idx.rows_of("A999")) == len(idx.rows_of("bad")) == len(idx.rows_of("A404")) == 0


@pytest.mark.parametrize("q,want", [
    ("ada", [ADA, ZED]), ("muller", [ADA]), ("mül", [ADA]), ("m", []), ("ada st", [ZED]), ("stone ada", [ZED]),
    ("miller lu", [BOB]), ("nobody", []), ("ada nobody", []), ("", []), ("mil", [BOB]), ("b stone", [ZED])])
def test_search(small_store, q, want):
    idx = small_store.author_index
    assert [int(idx.ids[i]) for i in idx.search(q)] == want


def test_search_prefers_exact_tokens():
    pairs = [(1, r) for r in range(9)] + [(2, r) for r in range(3)]
    idx = au.AuthorIndex(au.build_arrays(pairs, {1: "Yan Lecunov", 2: "Yann LeCun"}))
    assert [int(idx.ids[i]) for i in idx.search("lecun")] == [2, 1]
    assert [int(idx.ids[i]) for i in idx.search("yan lecun", 1)] == [1]     # 各相符一個完整詞時依篇數


def test_save_load_roundtrip(small_store, tmp_path):
    a = au.build_arrays([(7, 1), (7, 3), (8, 2), (8, 3), (8, 4)], {7: "Émile X", 8: None})
    au.save(tmp_path / "authors", a, 10)
    idx = au.AuthorIndex.load(tmp_path / "authors", 10)
    assert idx.names == ["", "Émile X"] and idx.rows_of("A8").tolist() == [2, 3, 4]
    assert [int(idx.ids[i]) for i in idx.search("emile")] == [7]
    with pytest.raises(au.AuthorIndexMissing):
        au.AuthorIndex.load(tmp_path / "authors", 11)          # 資料列數不同 → 要重建
    with pytest.raises(au.AuthorIndexMissing):
        au.AuthorIndex.load(tmp_path / "none", 10)


def test_collect_from_openalex(tmp_path):
    con = common.open_rw(tmp_path / "openalex.sqlite")
    rec = [(0, "ok", [{"id": "A1", "name": "One"}, {"id": None, "name": "Nameless"}]), (1, "ok", [{"id": "A1", "name": "One"}]),
           (2, "not_found", [{"id": "A2", "name": "Two"}]), (99, "ok", [{"id": "A1", "name": "One"}])]
    con.executemany("INSERT INTO works(row,status,authors_json) VALUES(?,?,?)", [(r, s, json.dumps(a)) for r, s, a in rec])
    con.commit()
    pairs, names, papers = collect(con, 10)
    con.close()
    assert pairs.tolist() == [[1, 0], [1, 1]] and names == {1: "One"} and papers == 2


# ---------------------------------------------------------------- filter

def test_author_filter(small_store):
    got = eligible_rows(small_store, {"and": [{"authors": {"match": {"value": "A101"}}}]})
    assert np.array_equal(got, small_store.ada_rows)
    lo, hi = svc.year_bounds(2009)
    got = eligible_rows(small_store, {"and": [{"authors": {"match": {"value": "A101"}}}, {"v1_ts": {"range": {"gte": lo, "lt": hi}}}]})
    ts = small_store.v1_ts[small_store.ada_rows]
    assert np.array_equal(got, small_store.ada_rows[(ts >= lo) & (ts < hi)])
    for bad in ({"range": {"gt": 1}}, {"match": {"any": ["A1"]}}, {"match": {"value": 5}}):
        with pytest.raises(ValueError):
            eligible_rows(small_store, {"authors": bad})


# ---------------------------------------------------------------- API

def test_author_endpoints(client, small_store):
    body = client.get("/api/authors", params={"q": "ada"}).json()
    assert [d["id"] for d in body] == ["A101", "A303"]
    assert set(body[0]) == {"id", "name", "count", "first_year", "last_year", "labels"}
    assert body[0]["name"] == "Ada Müller" and body[0]["count"] == len(small_store.ada_rows) and len(body[0]["labels"]) <= 3
    assert client.get("/api/authors/A202").json()["name"] == "Bob Miller-Łu"
    assert client.get("/api/authors/A999").status_code == 404
    assert client.get("/api/authors", params={"q": ""}).status_code == 422


def test_author_timeline(client, small_store):
    r = client.get("/api/timeline", params={"entity_type": "author", "entity_id": "A101"})
    assert r.status_code == 200
    body = r.json()
    ent = body["entity"]
    assert ent["label"] == "Ada Müller" and ent["min_papers"] == svc.AUTHOR_MIN_PER_YEAR
    assert ent["author"]["count"] == ent["count"] == len(small_store.ada_rows)
    assert ent["compare_min_papers"] == terms_svc.AUTHOR_COMPARE_MIN_PAPERS
    assert sum(y["count"] for y in body["years"]) == ent["dated"]
    big = [y for y in body["years"] if y["count"] >= svc.AUTHOR_MIN_PER_YEAR]
    assert all(y["shift"] for y in big[1:]) and big[0]["shift"] is None
    assert client.get("/api/timeline", params={"entity_type": "author", "entity_id": "A999"}).status_code == 404


def test_category_timeline_unchanged(client):
    ent = client.get("/api/timeline", params={"entity_id": "cs.CL"}).json()["entity"]
    assert ent["min_papers"] == 20 and ent["label"] == "cs.CL" and "author" not in ent
    assert terms_svc._params()["min_count"] == terms_svc.MIN_COUNT == 8           # 離線快取的簽章靠它不變


def test_author_representatives(client, small_store):
    r = client.get("/api/timeline/representatives", params={"entity_type": "author", "entity_id": "A101", "year": 2009, "k": 3})
    body = r.json()
    assert r.status_code == 200 and len(body["results"]) == 3
    assert all(p["row"] in small_store.ada_rows and p["v1"].startswith("2009") for p in body["results"])
    assert body["query"]["filter"]["and"][0] == {"authors": {"match": {"value": "A101"}}}
    assert body["query"]["vector"] == "centroid Ada Müller 2009"


def test_author_compare_threshold(client):
    p = {"entity_type": "author", "entity_id": "A101", "a_from": 2008, "a_to": 2008, "b_from": 2009, "b_to": 2010}
    assert client.get("/api/timeline/compare", params=p).status_code == 200       # 12 篇，類別門檻是 20
    p["entity_id"] = "A202"
    assert client.get("/api/timeline/compare", params=p).status_code == 400


@pytest.mark.parametrize("engine", ["exact", "exact-per-column"])
def test_vertical_author_scope(client, small_store, engine):
    seed = int(small_store.ada_rows[len(small_store.ada_rows) // 2])
    if engine == "exact":
        r = client.post("/api/vertical", json={"seed_row": seed, "scope": "author", "scope_value": "A101", "k": 5})
        assert r.status_code == 200
        out = r.json()
    else:
        from app.backend.engine.exact import ExactEngine

        class Wrapped:                                        # 不是 ExactEngine 的實例 → 走 per_column
            name, search = "wrapped", staticmethod(ExactEngine(small_store).search)
        out = vsvc.vertical(seed, scope="author", scope_value="A101", k=5, engine=Wrapped(), store=small_store)
    assert out["scope"] == {"scope": "author", "category": None, "author": "A101"}
    assert vsvc.check_result_invariants(small_store, out) == []
    t0 = small_store.v1_ts[seed]
    ts = small_store.v1_ts[small_store.ada_rows]
    assert out["before"]["query"]["eligible"] == int(((ts >= 0) & (ts < t0)).sum())
    assert out["after"]["query"]["eligible"] == int((ts > t0).sum())
    assert {"authors": {"match": {"value": "A101"}}} in out["after"]["query"]["filter"]["and"]


def test_vertical_author_scope_errors(client):
    for val in (None, "A999", "bad"):
        assert client.post("/api/vertical", json={"seed_row": 0, "scope": "author", "scope_value": val}).status_code == 422


def test_paper_authors(client, small_store, tmp_path):
    row = int(small_store.ada_rows[0])
    assert client.get(f"/api/papers/{row}/authors").json() == []                  # 沒有 OpenAlex 資料
    con = common.open_rw(tmp_path / "openalex.sqlite")
    con.execute("INSERT INTO works(row,status,authors_json,refs_json) VALUES(?,?,?,?)", (row, "ok", json.dumps(
        [{"id": "A101", "name": "Ada Müller"}, {"id": "A404", "name": "Solo Person"}, {"id": "A101", "name": "Ada Müller"},
         {"id": None, "name": "No Id"}]), "[]"))
    con.commit()
    con.close()
    got = client.get(f"/api/papers/{row}/authors").json()
    assert got == [{"id": "A101", "name": "Ada Müller", "count": len(small_store.ada_rows)},
                   {"id": None, "name": "Solo Person", "count": 1}, {"id": None, "name": "No Id", "count": 1}]
    assert client.get("/api/papers/99999999/authors").status_code == 404


def test_missing_index_is_503(client, small_store):
    idx = small_store.author_index
    small_store.author_index = None
    try:
        au.reset_cache()
        assert client.get("/api/authors", params={"q": "ada"}).status_code == 503
        assert client.get("/api/timeline", params={"entity_type": "author", "entity_id": "A101"}).status_code == 503
        assert client.post("/api/vertical", json={"seed_row": 0, "scope": "author", "scope_value": "A101"}).status_code == 503
        assert client.get("/api/timeline", params={"entity_id": "cs.CL"}).status_code == 200
    finally:
        small_store.author_index = idx


def test_shift_prompt_for_author_keeps_category_cache_key(small_store):
    from app.backend.llm import tasks
    a, b = [int(r) for r in small_store.ada_rows[:2]], [int(r) for r in small_store.ada_rows[-2:]]
    cat = tasks.shift_task(small_store, "cs.CL", 2010, a, b)
    aut = tasks.shift_task(small_store, "A101", 2010, a, b, author="Ada Müller")
    assert "entity_type" not in cat.cache_input and cat.user.startswith("Category: cs.CL")
    assert cat.system == tasks.SHIFT_SYSTEM and "arXiv\ncategory" in cat.system
    assert aut.cache_input["entity_type"] == "author" and aut.user.startswith("Author: Ada Müller")
    assert "category" not in aut.system and "one\nauthor changed" in aut.system

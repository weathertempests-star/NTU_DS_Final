"""收藏、清單、併入訪客收藏，以及依收藏推薦論文。

用小型 Dataset/arxiv_small；作者名單由測試指定，帳號資料庫放在 tmp_path。
執行：.venv/bin/python -m pytest app/backend/tests/test_library.py -q
"""
import json

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend import config
from app.backend.accounts import library as lib
from app.backend.accounts import security, users
from app.backend.api import auth as api_auth
from app.backend.api import library as api_library
from app.backend.api import saved as api_saved
from app.backend.data import authors as au
from app.backend.data import store as store_mod
from app.backend.data.store import DataStore
from app.backend.engine.exact import ExactEngine
from app.backend.engine.filters import eligible_rows
from app.backend.engine.router import RouterEngine
from app.backend.openalex import store as oa_store
from app.backend.services import recommend as rec

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"
PW = "correct horse 42"
ADA = "A101"


@pytest.fixture(scope="module")
def store():
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE)
    rows = np.asarray(s.label_rows("cs.CL"), dtype=np.int64)
    s.author_index = au.AuthorIndex(au.build_arrays([(101, r) for r in rows[:6]], {101: "Ada Müller"}))
    yield s
    s.close()


@pytest.fixture
def app(store, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "USER_DATA_DIR", tmp_path / "users")
    monkeypatch.setattr(config, "DATA_CACHE_DIR", tmp_path)              # 沒有 OpenAlex 資料
    monkeypatch.setattr(security, "SCRYPT", {"n": 16, "r": 8, "p": 1})
    store_mod.set_store(store)
    oa_store.reset_cache()
    a = FastAPI()
    for m in (api_auth, api_library, api_saved):
        a.include_router(m.router, prefix="/api")
    yield a
    oa_store.reset_cache()
    store_mod.set_store(None)
    users.per_account.reset()
    users.per_client.reset()


def signed_in(app, name):
    c = TestClient(app)
    assert c.post("/api/auth/register", json={"username": name, "password": PW}).status_code == 201
    return c


@pytest.fixture
def client(app):
    return signed_in(app, "ada")


def paper(store, row, **kw):
    return {"kind": "paper", "key": store.arxiv_id(row), "row": int(row), **kw}


def put(c, item):
    r = c.put("/api/library/items", json=item)
    assert r.status_code == 200, r.text
    return r.json()


def load(c):
    return c.get("/api/library").json()


def code(r):
    return r.status_code, r.json()["detail"]["code"]


SEARCH = json.dumps(["graph neural network", "cs.LG", 2009, None], separators=(",", ":"))


# ---------------------------------------------------------------- 收藏

def test_library_needs_sign_in(app, store):
    c = TestClient(app)
    for r in (c.get("/api/library"), c.put("/api/library/items", json=paper(store, 3)), c.post("/api/library/lists", json={"name": "x"}),
              c.post("/api/library/items/remove", json={"items": [paper(store, 3)]}), c.post("/api/library/import", json={"items": []})):
        assert code(r) == (401, "auth_required")


def test_save_each_kind(client, store):
    cl = int(store.label_rows("cs.CL")[0])
    put(client, paper(store, cl))
    put(client, {"kind": "author", "key": ADA})
    put(client, {"kind": "category", "key": "cs.CL"})
    put(client, {"kind": "search", "key": '[ "graph  neural network", "cs.LG", 2009, null ]'})
    got = load(client)
    assert got["lists"] == []
    assert [(i["kind"], i["key"]) for i in got["items"]] == [                # 最近收藏的在前
        ("search", SEARCH), ("category", "cs.CL"), ("author", ADA), ("paper", store.arxiv_id(cl))]
    assert [i["label"] for i in got["items"]][:3] == ["graph neural network・cs.LG・2009–", "cs.CL", "Ada Müller"]
    p = got["items"][3]
    assert p["row"] == cl and p["label"] == store.papers([cl], abstract=False)[0]["title"] and p["note"] == "" and p["lists"] == []


@pytest.mark.parametrize("item", [
    {"kind": "paper", "key": "9999.99999"}, {"kind": "paper", "key": "9999.99999", "row": 0}, {"kind": "paper", "key": "x" * 40},
    {"kind": "author", "key": "A999"}, {"kind": "author", "key": "Ada"}, {"kind": "category", "key": "cs.NOPE"},
    {"kind": "search", "key": "graph"}, {"kind": "search", "key": '["",null,null,null]'}, {"kind": "search", "key": '["x","cs.NOPE",null,null]'},
    {"kind": "search", "key": '["x",null,2020,2010]'}, {"kind": "search", "key": '["x",null,true,null]'}, {"kind": "search", "key": '["x",null,null]'}])
def test_unknown_items_are_rejected(client, item):
    assert code(client.put("/api/library/items", json=item)) == (404, "unknown_item")
    assert load(client)["items"] == []


def test_invalid_kind(client):
    assert client.put("/api/library/items", json={"kind": "topic", "key": "x"}).status_code == 422


def test_row_is_only_a_hint(client, store):
    """資料換過、列號對不上時，依 arXiv ID 找回正確的列。"""
    it = {"kind": "paper", "key": store.arxiv_id(777)}
    assert put(client, {**it, "row": 5})["row"] == 777
    out = client.post("/api/saved/resolve", json={"items": [{**it, "row": 5}, it, {**it, "row": 10 ** 9}, {**it, "row": -1}]}).json()["items"]
    assert [p["row"] for p in out] == [777] * 4


def test_saving_twice_keeps_one_item_and_partial_updates(client, store):
    lid = client.post("/api/library/lists", json={"name": "待讀"}).json()["id"]
    a = put(client, paper(store, 9, note="  先看第三節 ", lists=[lid]))
    assert a["note"] == "先看第三節" and a["lists"] == [lid]
    assert put(client, paper(store, 9)) == a                                 # 沒給的欄位不變
    assert put(client, paper(store, 9, note=""))["note"] == ""
    assert put(client, paper(store, 9, lists=[])) == {**a, "note": "", "lists": []}
    assert len(load(client)["items"]) == 1
    assert code(client.put("/api/library/items", json=paper(store, 9, note="x" * 2001))) == (422, "note_too_long")


def test_note_on_an_item_removed_elsewhere(client, store):
    """別的裝置取消收藏後，舊畫面存筆記不能悄悄把它加回來。"""
    it = paper(store, 9)
    put(client, it)
    assert put(client, {**it, "note": "n", "create": False})["note"] == "n"
    client.post("/api/library/items/remove", json={"items": [it]})
    assert code(client.put("/api/library/items", json={**it, "note": "n2", "create": False})) == (409, "item_removed")
    assert load(client)["items"] == []


def test_remove_and_restore(client, store):
    lid = client.post("/api/library/lists", json={"name": "待讀"}).json()["id"]
    old = put(client, paper(store, 9, note="n", lists=[lid]))
    put(client, paper(store, 10))
    assert client.post("/api/library/items/remove", json={"items": [paper(store, 9), paper(store, 11)]}).json() == {"removed": 1}
    assert [i["row"] for i in load(client)["items"]] == [10]
    back = put(client, {k: old[k] for k in ("kind", "key", "row", "note", "lists", "saved_at")})
    assert back == old and [i["row"] for i in load(client)["items"]] == [10, 9]        # 順序也復原
    assert put(client, paper(store, 12, saved_at=2 ** 60))["saved_at"] < 2 ** 50         # 不接受未來的時間


def test_item_limit(client, store, monkeypatch):
    monkeypatch.setattr(lib, "MAX_ITEMS", 2)
    put(client, paper(store, 1))
    put(client, paper(store, 2))
    assert code(client.put("/api/library/items", json=paper(store, 3))) == (409, "library_full")
    put(client, paper(store, 2, note="已收藏的仍可改"))
    r = client.post("/api/library/import", json={"items": [paper(store, 2), paper(store, 3)]})
    assert code(r) == (409, "library_full") and len(load(client)["items"]) == 2         # 整批復原


# ---------------------------------------------------------------- 清單

def test_lists(client, store):
    new = lambda name: client.post("/api/library/lists", json={"name": name})
    a, b = new(" 詞向量\n 脈絡 ").json(), new("Attention").json()
    assert a["name"] == "詞向量 脈絡"
    assert code(new("attention")) == (409, "list_exists")
    assert code(new("  ")) == code(new("x" * 41)) == (422, "bad_list_name")
    put(client, paper(store, 1))
    put(client, paper(store, 2))
    refs = {"items": [paper(store, 1), paper(store, 2), paper(store, 3)]}      # 3 沒有收藏，略過
    url = f"/api/library/lists/{a['id']}"
    assert client.post(f"{url}/items", json=refs).json() == {"changed": 2}
    assert client.post(f"{url}/items", json=refs).json() == {"changed": 0}
    assert client.post(f"{url}/items", json={"items": [paper(store, 1)], "add": False}).json() == {"changed": 1}
    assert {i["row"]: i["lists"] for i in load(client)["items"]} == {1: [], 2: [a["id"]]}
    assert client.patch(url, json={"name": "詞向量"}).json()["name"] == "詞向量"
    assert client.patch(url, json={"name": "詞向量"}).status_code == 200       # 改成自己原本的名稱
    assert code(client.patch(url, json={"name": "ATTENTION"})) == (409, "list_exists")
    assert client.delete(url).status_code == 200 and code(client.delete(url)) == (404, "unknown_list")
    got = load(client)
    assert [x["id"] for x in got["lists"]] == [b["id"]] and len(got["items"]) == 2 and not any(i["lists"] for i in got["items"])


def test_list_limit(client, monkeypatch):
    monkeypatch.setattr(lib, "MAX_LISTS", 1)
    assert client.post("/api/library/lists", json={"name": "a"}).status_code == 201
    assert code(client.post("/api/library/lists", json={"name": "b"})) == (409, "too_many_lists")


def test_accounts_are_isolated(app, client, store):
    lid = client.post("/api/library/lists", json={"name": "a"}).json()["id"]
    put(client, paper(store, 1, note="private", lists=[lid]))
    eve = signed_in(app, "eve")
    assert load(eve) == {"items": [], "lists": []}
    put(eve, paper(store, 1))
    for r in (eve.put("/api/library/items", json=paper(store, 1, lists=[lid])), eve.patch(f"/api/library/lists/{lid}", json={"name": "z"}),
              eve.delete(f"/api/library/lists/{lid}"), eve.post(f"/api/library/lists/{lid}/items", json={"items": [paper(store, 1)]})):
        assert code(r) == (404, "unknown_list")
    assert eve.post("/api/library/items/remove", json={"items": [paper(store, 1)]}).json() == {"removed": 1}
    mine = load(client)
    assert mine["items"][0]["note"] == "private" and mine["items"][0]["lists"] == [lid] and mine["lists"][0]["name"] == "a"


def test_changes_need_same_origin(client, store):
    h = {"sec-fetch-site": "cross-site"}
    assert client.put("/api/library/items", json=paper(store, 1), headers=h).status_code == 403
    assert load(client)["items"] == []


# ---------------------------------------------------------------- 併入

def test_import_merges_with_existing_items(client, store):
    lid = client.post("/api/library/lists", json={"name": "待讀"}).json()["id"]
    put(client, paper(store, 1, note="帳號裡的筆記", saved_at=5000))
    put(client, paper(store, 2, saved_at=6000))
    body = {"lists": ["待讀", "空清單"], "items": [
        paper(store, 1, note="訪客的筆記", lists=["待讀"], saved_at=1000),
        paper(store, 2, note="訪客的筆記", saved_at=1000),
        paper(store, 3, note="新的", lists=["新清單", "待讀"], saved_at=7000),
        paper(store, 3), {"kind": "category", "key": "cs.CL"}, {"kind": "category", "key": "cs.NOPE"}, {"kind": "paper", "key": "nope"}]}
    out = client.post("/api/library/import", json=body).json()
    assert out == {"added": 2, "updated": 2, "skipped": 2}
    got = load(client)
    names = {x["id"]: x["name"] for x in got["lists"]}
    assert sorted(names.values()) == ["待讀", "新清單", "空清單"] and names[lid] == "待讀"
    by = {i["key"]: i for i in got["items"]}
    one, two, three = (by[store.arxiv_id(r)] for r in (1, 2, 3))
    assert one["note"] == "帳號裡的筆記" and one["lists"] == [lid] and one["saved_at"] == 5000
    assert two["note"] == "訪客的筆記"
    assert three["note"] == "新的" and sorted(names[i] for i in three["lists"]) == ["待讀", "新清單"] and three["saved_at"] == 7000
    assert client.post("/api/library/import", json=body).json() == {"added": 0, "updated": 0, "skipped": 2}
    assert load(client) == got


def test_import_and_resolve_without_author_index(client, store, monkeypatch, tmp_path):
    monkeypatch.setattr(store, "author_index", None)
    monkeypatch.setattr(store, "cache_dir", tmp_path)
    items = [paper(store, 1), {"kind": "author", "key": ADA}, paper(store, 2)]
    out = client.post("/api/library/import", json={"items": items}).json()
    assert (out["added"], out["skipped"]) == (2, 1)
    got = client.post("/api/saved/resolve", json={"items": items}).json()["items"]
    assert [g and g["row"] for g in got] == [1, None, 2]
    assert client.put("/api/library/items", json=items[1]).status_code == 503


# ---------------------------------------------------------------- 顯示內容

def test_resolve_keeps_order_and_needs_no_account(app, store):
    c = TestClient(app)
    items = [{"kind": "search", "key": SEARCH}, paper(store, 8), {"kind": "category", "key": "cs.CL"}, {"kind": "author", "key": ADA},
             {"kind": "paper", "key": "nope"}, paper(store, 3), {"kind": "category", "key": "nope"}, {"kind": "author", "key": "A9"}]
    got = c.post("/api/saved/resolve", json={"items": items}).json()["items"]
    assert got[0] == {"q": "graph neural network", "cat": "cs.LG", "from": 2009, "to": None}
    assert got[1] == store.papers([8], abstract=False)[0] and got[5]["row"] == 3
    assert got[2] == {"label": "cs.CL", "count": store.label_count("cs.CL")}
    assert got[3]["name"] == "Ada Müller" and got[3]["count"] == 6
    assert got[4] is got[6] is got[7] is None
    assert c.post("/api/saved/resolve", json={"items": []}).json() == {"items": []}
    bad = [{"kind": "search", "key": k} for k in ('["x","cs.NOPE",null,null]', '["x",null,2020,2010]', "x")]
    assert c.post("/api/saved/resolve", json={"items": bad}).json()["items"] == [None] * 3         # 與收藏時的檢查相同
    assert c.post("/api/saved/resolve", json={"items": [paper(store, 1)] * 201}).status_code == 422


# ---------------------------------------------------------------- 推薦

def brute(store, seeds, flt, depth):
    """參考實作：每個種子用 float64 算全部內積，取符合條件的前 depth 名；先比最好的名次，再比 RRF 分數。"""
    ok = eligible_rows(store, flt)
    X, score, sims, best = store.X.astype(np.float64), {}, {}, {}
    for s in seeds:
        d = X[ok] @ (X[s] / np.linalg.norm(X[s]))
        for rank, j in enumerate(np.lexsort((ok, -d.astype(np.float32)))[:depth], 1):
            r = int(ok[j])
            score[r] = score.get(r, 0) + 1 / (60 + rank)
            best[r] = min(rank, best.get(r, rank))
            sims.setdefault(r, []).append(float(d[j]))
    return sorted(score, key=lambda r: (best[r], -score[r], r)), sims


@pytest.mark.parametrize("kw", [{}, {"category": "cs.CL"}, {"category": "cs.LG", "year_from": 2008, "year_to": 2008}, {"year_to": 2007}])
def test_recommend_matches_brute_force_and_respects_the_filter(store, app, kw):
    seeds = [int(r) for r in store.label_rows("cs.CL")[:3]] + [int(store.label_rows("stat.ML")[4])]
    saved = seeds + [int(r) for r in store.label_rows("cs.LG")[:40]]
    out = rec.recommend(seeds, exclude=saved, k=15, engine=ExactEngine(store), store=store, **kw)
    q, rows = out["query"], [p["row"] for p in out["results"]]
    want, sims = brute(store, seeds, q["filter"], 15 + rec.MARGIN)
    assert rows == [r for r in want if r in rows] and rows == want[:len(rows)]          # 小型資料沒有同名論文，順序應完全相同
    assert len(rows) == min(15, len(want)) and not set(rows) & set(saved)
    assert q["eligible"] == len(eligible_rows(store, q["filter"])) and q["excluded"] == len(set(saved)) and q["purpose"] == "recommend"
    assert [s["row"] for s in out["seeds"]] == seeds and all(s["title"] for s in out["seeds"])
    for p in out["results"]:
        assert p["similarity"] == pytest.approx(max(sims[p["row"]]), abs=1e-4)
        assert p["near"][0]["similarity"] == p["similarity"] and p["near_count"] == len(sims[p["row"]])
        assert {n["row"] for n in p["near"]} <= set(seeds)
        year = int(p["v1"][:4])
        assert kw.get("category") in (None, *p["labels"]) and kw.get("year_from", 0) <= year <= kw.get("year_to", 9999)


def test_recommend_covers_every_topic(store):
    """五篇相近的收藏加上一篇不同主題的：只收藏一篇的主題仍在最前面幾名裡，不會被較多的那個主題擠掉。"""
    eng = ExactEngine(store)
    a, b = int(store.label_rows("cs.CL")[0]), int(store.label_rows("astro-ph")[0])
    near_a = [r for r in eng.search(store.X[a], None, 12).rows.tolist() if r != a][:4]
    out = rec.recommend([a, *near_a, b], k=20, engine=eng, store=store)["results"]
    assert [p["best_rank"] for p in out] == sorted(p["best_rank"] for p in out)
    assert b in {p["near"][0]["row"] for p in out[:6]} and sum(p["near"][0]["row"] == b for p in out) >= 3


@pytest.mark.parametrize("kw", [{}, {"category": "hep-th"}, {"year_from": 2008, "year_to": 2008}])
def test_recommend_gives_the_same_list_with_batched_search(store, kw):
    """router 引擎整批查詢，exact 引擎逐篇查詢；小型資料上名單應相同。"""
    router = RouterEngine(store, background=False, exact_below=500, rerank=1024)
    router.build()
    seeds = [int(r) for r in store.label_rows("cs.LG")[:3]] + [int(store.label_rows("hep-th")[5])]
    a, b = (rec.recommend(seeds, k=20, engine=e, store=store, **kw) for e in (router, ExactEngine(store)))
    assert a["query"]["engine"] == "router/pca96" and a["query"]["eligible"] == b["query"]["eligible"]
    assert [p["row"] for p in a["results"]] == [p["row"] for p in b["results"]]


def test_recommend_drops_reposted_titles(store, monkeypatch):
    seed = int(store.label_rows("cs.CL")[0])
    first = rec.recommend([seed], k=3, engine=ExactEngine(store), store=store)["results"]
    real, clone = store.payload, first[0]["row"]
    monkeypatch.setattr(store, "payload", lambda r: {**real(r), "title": real(seed)["title"].upper()} if r == clone else real(r))
    rows = [p["row"] for p in rec.recommend([seed], k=3, engine=ExactEngine(store), store=store)["results"]]
    assert clone not in rows and rows[:2] == [p["row"] for p in first[1:]] and len(rows) == 3


def test_recommend_endpoint(app, store):
    c = TestClient(app)                                                       # 不需要登入
    r = c.post("/api/saved/recommend", json={"seeds": [3, 3, 4], "exclude": [3, 4, 5, 10 ** 9], "k": 5, "engine": "exact"})
    assert r.status_code == 200 and len(r.json()["results"]) == 5
    assert r.json()["query"]["seeds"] == [3, 4] and r.json()["query"]["excluded"] == 3
    post = lambda **kw: c.post("/api/saved/recommend", json={"seeds": [3], "engine": "exact", **kw}).status_code
    assert post(seeds=[]) == post(seeds=list(range(13))) == post(category="cs.NOPE") == post(year_from=2010, year_to=2000) == post(k=0) == 422
    assert post(engine="nope") == 422 and post(seeds=[store.n]) == 404

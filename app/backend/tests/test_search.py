"""文字搜尋（services/search.py、POST /api/search）：filter 一定成立、融合、錨點質心、錯誤碼。

標題索引建在 tmp_path（小型資料前 LIMIT 篇）；引擎用 exact_below 調低的 RouterEngine。
執行：python -m pytest app/backend/tests/test_search.py -q
"""
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend import config
from app.backend.api import search as api_search
from app.backend.data import store as store_mod
from app.backend.data.store import DataStore
from app.backend.engine import lexical as lx
from app.backend.engine.filters import eligible_rows
from app.backend.engine.router import RouterEngine
from app.backend.services import search as svc
from app.backend.services.timeline import year_bounds

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"
LIMIT = 20_000

pytestmark = pytest.mark.skipif(not (SMALL_CACHE / "v1_ts.npy").exists() or
                                not (SMALL_DATA / "vectors.npy").exists(),
                                reason="需要 Dataset/arxiv_small 與 app/data_cache_small")


@pytest.fixture(autouse=True)
def _no_openalex_db(tmp_path_factory, monkeypatch):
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


@pytest.fixture(scope="module")
def index(store, tmp_path_factory):
    d = tmp_path_factory.mktemp("title_index")
    lx.build_title_index(store, d, limit=LIMIT, log=None)
    return lx.TitleIndex(d)


@pytest.fixture(scope="module")
def engine(store):
    r = RouterEngine(store, background=False, exact_below=500, rerank=1024)
    r.build()
    return r


def no_encoder(text):
    return None


def run(store, index, engine, text, **kw):
    return svc.search(text, store=store, index=index, engine=engine, encoder=no_encoder, **kw)


def busiest_label(store, limit=LIMIT):
    j = np.bincount(store.first_label[:limit][store.first_label[:limit] >= 0]).argmax()
    return store.labels_vocab[int(j)]


def test_title_query_finds_paper_first(store, index, engine):
    title = store.payload(42)["title"]
    out = run(store, index, engine, title, k=5)
    assert out["results"][0]["row"] == 42
    q = out["query"]
    assert q["purpose"] == "search" and q["mode"] == "hybrid" and q["vector_source"] == "anchor"
    assert q["filter"] is None and q["eligible"] == store.n
    assert q["engine"].startswith("router/")
    r0 = out["results"][0]
    assert r0["lexical_rank"] == 1 and r0["similarity"] is not None and r0["score"] > 0
    assert {"title", "authors", "labels", "v1", "importance"} <= set(r0)


def test_results_satisfy_category_and_years(store, index, engine):
    cat = busiest_label(store)
    year = int(np.median(store.v1_ts[:LIMIT]) // (365.25 * 86400) + 1970)
    out = run(store, index, engine, "quantum field theory", category=cat, year_from=year - 1, year_to=year, k=30)
    lo, hi = year_bounds(year - 1)[0], year_bounds(year)[1]
    assert out["results"], "應該有結果"
    for p in out["results"]:
        assert cat in p["labels"] and lo <= p["v1_ts"] < hi
    flt = out["query"]["filter"]
    assert out["query"]["eligible"] == len(eligible_rows(store, flt))
    rows = [p["row"] for p in out["results"]]
    assert len(rows) == len(set(rows))
    assert all(a["score"] >= b["score"] for a, b in zip(out["results"], out["results"][1:]))


def test_typo_reports_correction(store, index, engine):
    out = run(store, index, engine, "neural netwroks", k=5)
    assert {"from": "netwrok", "to": "network"} in out["query"]["corrections"]
    assert out["results"]


def test_vector_only_results_beyond_lexical(store, index, engine):
    """詞比對只涵蓋前 LIMIT 篇；向量搜尋涵蓋全部，所以融合結果可以有 LIMIT 之後的論文。"""
    out = run(store, index, engine, "black hole entropy", k=50)
    assert any(p["lexical_rank"] is None and p["vector_rank"] is not None for p in out["results"])


def test_encoder_vector_is_used(store, index, engine):
    vec = store.X[1000] / np.linalg.norm(store.X[1000])
    out = svc.search("≈≈ ++ ##", store=store, index=index, engine=engine, encoder=lambda t: vec, k=3)
    assert out["query"]["mode"] == "vector" and out["query"]["vector_source"] == "encoder"
    assert out["results"][0]["row"] == 1000 or out["results"][0]["similarity"] >= 0.999


def test_encoder_gets_corrected_text(store, index, engine):
    """拼錯的字先更正再編碼；沒有更正時原文照送（大小寫、標點不動）。"""
    seen = []
    vec = store.X[5].astype(np.float32)
    svc.search("nueral networks", store=store, index=index, engine=engine, encoder=lambda t: seen.append(t) or vec, k=3)
    out = svc.search("Neural Networks", store=store, index=index, engine=engine, encoder=lambda t: seen.append(t) or vec, k=3)
    assert seen == ["neural networks", "Neural Networks"]
    assert out["query"]["corrections"] == []


def test_no_match_no_encoder_is_empty(store, index, engine):
    out = run(store, index, engine, "≈≈ ++ ##", k=5)
    assert out["results"] == [] and out["query"]["mode"] == "lexical" and out["query"]["vector_source"] is None


@pytest.mark.parametrize("kw", [{"category": "no.such"}, {"year_from": 2010, "year_to": 2005}, {"k": 0}])
def test_invalid_args(store, index, engine, kw):
    with pytest.raises(ValueError):
        run(store, index, engine, "graph", **kw)
    with pytest.raises(ValueError):
        run(store, index, engine, "   ")


def test_rrf_orders_by_fused_rank():
    rows, s = svc.rrf([np.array([5, 1, 2]), np.array([1, 9])])
    assert rows.tolist()[0] == 1 and set(rows.tolist()) == {1, 2, 5, 9}
    assert np.all(np.diff(s) <= 0)


# ---------------------------------------------------------------- API

@pytest.fixture
def client(store, index, engine, monkeypatch):
    store_mod.set_store(store)
    monkeypatch.setattr(svc, "get_title_index", lambda s: index)
    monkeypatch.setattr(svc, "default_engine", lambda: engine)
    from app.backend.services import embed
    monkeypatch.setattr(embed, "encode", no_encoder)
    app = FastAPI()
    app.include_router(api_search.router, prefix="/api")
    yield TestClient(app)
    store_mod.set_store(None)


def test_api_ok(client, store):
    r = client.post("/api/search", json={"text": store.payload(7)["title"], "k": 3})
    assert r.status_code == 200
    body = r.json()
    assert body["results"][0]["row"] == 7 and body["query"]["k"] == 3


def test_api_errors(client, monkeypatch):
    assert client.post("/api/search", json={"text": ""}).status_code == 422
    assert client.post("/api/search", json={"text": "x", "k": 1000}).status_code == 422
    assert client.post("/api/search", json={"text": "graph", "category": "no.such"}).status_code == 422

    def missing(s):
        raise lx.SearchIndexMissing("no index")
    monkeypatch.setattr(svc, "get_title_index", missing)
    r = client.post("/api/search", json={"text": "graph"})
    assert r.status_code == 503 and r.json()["detail"] == "search_index_missing"


# ---------------------------------------------------------------- 被引數先驗、標題完全相符

def test_prior_reorders_single_word_query(store, index, engine):
    """單一常見詞：給某篇高先驗，它應該排到第一（模擬 attention → Attention Is All You Need）。"""
    base = run(store, index, engine, "model", k=20, prior=None)
    assert base["query"]["citation_prior"] is False
    top_lex = max(p["lexical"] for p in base["results"] if p["lexical"] is not None)
    tied = [p["row"] for p in base["results"] if p["lexical"] == top_lex]
    assert len(tied) >= 2, "需要詞比對同分的標題"
    target = tied[-1]
    prior = np.zeros(store.n, dtype=np.float32)
    prior[target] = 1.0
    out = run(store, index, engine, "model", k=20, prior=prior)
    assert out["query"]["citation_prior"] is True
    before = [p["row"] for p in base["results"]].index(target)
    after = [p["row"] for p in out["results"]].index(target)
    hit = out["results"][after]
    assert hit["lexical_rank"] == 1 and after < before   # 同分中排第一，融合名次也往前


def test_exact_title_beats_prior(store, index, engine):
    """查詢與某篇標題完全相同（至少 3 個詞）時，那篇排第一，即使其他論文先驗都是 1。"""
    row = next(r for r in range(100, LIMIT) if len(svc.normalize_title(store.payload(r)["title"]).split()) >= 4)
    title = store.payload(row)["title"]
    prior = np.ones(store.n, dtype=np.float32)
    prior[row] = 0.0
    out = run(store, index, engine, title.upper() + " ", k=5, prior=prior)
    assert out["results"][0]["row"] == row and out["results"][0]["exact_title"] is True
    assert all(not p["exact_title"] for p in out["results"][1:]
               if svc.normalize_title(p["title"]) != svc.normalize_title(title))


def test_exact_title_needs_three_words(store, index, engine):
    out = run(store, index, engine, "graph", k=5)
    assert not any(p["exact_title"] for p in out["results"])


def test_normalize_and_corrected_text():
    assert svc.normalize_title("Attention Is All You Need!") == "attention is all you need"
    tm = lx.TermMatch(token="atention", variants=[], correction="attention", prefix=False, head="attention")
    assert svc.corrected_text("Atention is all you need", [tm]) == "attention is all you need"


def test_citation_prior_none_without_openalex(store):
    assert svc.citation_prior(store) is None

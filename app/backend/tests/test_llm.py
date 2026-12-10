"""LLM 服務（WP6）的測試：一律注入假 client，不連網路；資料用小型資料 Dataset/arxiv_small。

執行：.venv/bin/python -m pytest app/backend/tests/test_llm.py -q
"""
import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.backend import config
from app.backend.api import llm as llm_api
from app.backend.data.store import DataStore, get_store
from app.backend.llm import tasks
from app.backend.llm.cache import cache_key, canonical_json
from app.backend.llm.service import LLMService, get_service

SMALL_DATA = config.REPO_ROOT / "Dataset/arxiv_small"
SMALL_CACHE = config.REPO_ROOT / "app/data_cache_small"


# ---------------------------------------------------------------------------
# fixtures 與假 client
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def small_store():
    """小型資料的 DataStore（不載向量；LLM 只需要標題、摘要與類別表）。"""
    s = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE, load_vectors=False)
    yield s
    s.close()


@pytest.fixture(scope="module")
def cl_rows(small_store):
    """cs.CL 的前幾篇（小型資料內一定存在）。"""
    return [int(r) for r in small_store.label_rows("cs.CL")[:12]]


@pytest.fixture(autouse=True)
def online(monkeypatch):
    """預設：非離線、假裝有 key（真正的 client 一律由測試注入，不會建立）。"""
    monkeypatch.setattr(config, "DEMO_OFFLINE", False)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", "test-not-a-real-key")


def resp(obj=None, *, text=None, stop="end_turn"):
    """組一個長得像 anthropic Message 的物件。"""
    body = text if text is not None else json.dumps(obj)
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=body)],
        stop_reason=stop,
        usage=SimpleNamespace(input_tokens=100, output_tokens=20,
                              cache_creation_input_tokens=0, cache_read_input_tokens=0),
        _request_id="req_test",
    )


class FakeClient:
    """依序回傳預先排好的回應；回應可以是 callable(kwargs) 或例外。記錄每次呼叫的參數。"""

    def __init__(self, *responses):
        self.queue = list(responses)
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if not self.queue:
            raise AssertionError("FakeClient: no more responses queued")
        r = self.queue.pop(0)
        if isinstance(r, Exception):
            raise r
        return r(kwargs) if callable(r) else r


def make_service(tmp_path, client=None):
    return LLMService(client=client, cache_dir=tmp_path, model="claude-opus-5-5")


def make_app(store, service):
    app = FastAPI()
    app.include_router(llm_api.router, prefix="/api")
    app.dependency_overrides[get_store] = lambda: store
    app.dependency_overrides[get_service] = lambda: service
    return TestClient(app)


def numbers_in_prompt(kwargs):
    """從 user prompt 讀出候選編號（<paper n="k" ...>），n=0 是種子。"""
    import re
    text = kwargs["messages"][0]["content"]
    return [int(x) for x in re.findall(r'<paper n="(\d+)"', text) if int(x) > 0]


def label_all(kwargs):
    return resp({"results": [{"paper": n, "relation": "same_problem", "reason": f"r{n}"}
                             for n in numbers_in_prompt(kwargs)]})


# ---------------------------------------------------------------------------
# 工具函式
# ---------------------------------------------------------------------------
def test_cache_key_is_canonical():
    a = cache_key("relations", "m", {"rows": [1, 2], "seed_row": 3})
    b = cache_key("relations", "m", {"seed_row": 3, "rows": [1, 2]})
    assert a == b and len(a) == 64
    assert a != cache_key("relations", "m2", {"rows": [1, 2], "seed_row": 3})
    assert a != cache_key("shift", "m", {"rows": [1, 2], "seed_row": 3})
    assert canonical_json({"b": 1, "a": "中"}) == '{"a":"中","b":1}'


def test_markers_helpers():
    assert tasks.find_markers("A [3] and B [2, 7].") == [3, 2, 7]
    assert tasks.renumber_markers("A [3] and B [2, 9].", {3: 1, 2: 2}) == "A [1] and B [2]."
    assert tasks.renumber_markers("Only bad [9].", {}) == "Only bad."
    assert tasks.unique_rows([5, 3, 5, 7, 3], exclude=7) == [5, 3]


def test_format_citation():
    p = {"authors": "Tomas Mikolov, Kai Chen, Greg Corrado and Jeffrey Dean", "v1": "2013-01-16",
         "title": "Efficient Estimation of Word Representations in Vector Space", "arxiv_id": "1301.3781"}
    assert tasks.format_citation(p) == ("Mikolov et al. (2013). Efficient Estimation of Word "
                                        "Representations in Vector Space. arXiv:1301.3781.")
    assert tasks.format_citation({**p, "authors": "A Smith and B Jones"}).startswith("Smith and Jones (2013)")


# ---------------------------------------------------------------------------
# relations
# ---------------------------------------------------------------------------
def test_relations_live_then_cache(tmp_path, small_store, cl_rows):
    seed, rows = cl_rows[0], cl_rows[1:6]
    fake = FakeClient(label_all)
    api = make_app(small_store, make_service(tmp_path, fake))

    r = api.post("/api/llm/relations", json={"seed_row": seed, "rows": rows})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "live" and body["model"] == "claude-opus-5-5"
    assert [x["row"] for x in body["results"]] == rows
    assert all(x["relation"] in tasks.RELATIONS for x in body["results"])

    # 呼叫參數：effort low、結構化輸出；不送 temperature/top_p/thinking/tool_choice
    kw = fake.calls[0]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_config"]["effort"] == "low"
    assert kw["output_config"]["format"]["type"] == "json_schema"
    assert 4000 <= kw["max_tokens"] <= 8000
    for banned in ("temperature", "top_p", "top_k", "thinking", "tool_choice"):
        assert banned not in kw
    # prompt 只有標題與摘要：不含作者、arXiv id
    p0 = small_store.paper(rows[0])
    prompt = kw["messages"][0]["content"]
    assert p0["title"] in prompt and p0["arxiv_id"] not in prompt and p0["authors"] not in prompt

    # 第二次：快取命中，不再呼叫 API
    r2 = api.post("/api/llm/relations", json={"seed_row": seed, "rows": rows})
    assert r2.json()["source"] == "cache" and r2.json()["results"] == body["results"]
    assert len(fake.calls) == 1

    # 用量紀錄：一行、有 token 數、沒有 prompt 與 key
    lines = (tmp_path / "llm_usage.jsonl").read_text().splitlines()
    assert len(lines) == 1
    rec = json.loads(lines[0])
    assert rec["endpoint"] == "relations" and rec["input_tokens"] == 100 and rec["output_tokens"] == 20
    assert "test-not-a-real-key" not in lines[0] and p0["title"] not in lines[0]


def test_relations_retry_on_unknown_index(tmp_path, small_store, cl_rows):
    seed, rows = cl_rows[0], cl_rows[1:4]
    bad = resp({"results": [{"paper": 1, "relation": "extension", "reason": "x"},
                            {"paper": 2, "relation": "extension", "reason": "x"},
                            {"paper": 3, "relation": "extension", "reason": "x"},
                            {"paper": 99, "relation": "extension", "reason": "x"}]})
    fake = FakeClient(bad, label_all)
    out = tasks.relations(make_service(tmp_path, fake), small_store, seed, rows)
    assert len(fake.calls) == 2
    retry_msgs = fake.calls[1]["messages"]
    assert retry_msgs[1]["role"] == "assistant" and "[99]" in retry_msgs[2]["content"]
    assert [x["row"] for x in out["results"]] == rows
    assert {x["relation"] for x in out["results"]} == {"same_problem"}


def test_relations_drops_invalid_after_second_failure(tmp_path, small_store, cl_rows):
    seed, rows = cl_rows[0], cl_rows[1:4]
    bad = resp({"results": [{"paper": 1, "relation": "extension", "reason": "ok"},
                            {"paper": 7, "relation": "extension", "reason": "hallucinated"}]})
    fake = FakeClient(bad, bad)
    out = tasks.relations(make_service(tmp_path, fake), small_store, seed, rows)
    assert len(fake.calls) == 2
    assert out["results"] == [{"row": rows[0], "relation": "extension", "reason": "ok"}]
    assert all(x["row"] in rows for x in out["results"])


def test_relations_seed_and_duplicates_removed(tmp_path, small_store, cl_rows):
    seed = cl_rows[0]
    rows = [seed, cl_rows[1], cl_rows[1], cl_rows[2]]
    fake = FakeClient(label_all)
    out = tasks.relations(make_service(tmp_path, fake), small_store, seed, rows)
    assert [x["row"] for x in out["results"]] == [cl_rows[1], cl_rows[2]]


def test_invalid_json_then_valid(tmp_path, small_store, cl_rows):
    fake = FakeClient(resp(text="not json"), label_all)
    out = tasks.relations(make_service(tmp_path, fake), small_store, cl_rows[0], cl_rows[1:3])
    assert len(fake.calls) == 2 and len(out["results"]) == 2


def test_invalid_json_twice_is_error(tmp_path, small_store, cl_rows):
    fake = FakeClient(resp(text="nope"), resp(text="{}"))
    api = make_app(small_store, make_service(tmp_path, fake))
    r = api.post("/api/llm/relations", json={"seed_row": cl_rows[0], "rows": cl_rows[1:3]})
    assert r.status_code == 502 and r.json()["detail"] == "llm_invalid_output"


# ---------------------------------------------------------------------------
# stop_reason 與錯誤
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("stop,detail", [("refusal", "llm_refused"), ("max_tokens", "llm_truncated")])
def test_stop_reasons_not_cached(tmp_path, small_store, cl_rows, stop, detail):
    fake = FakeClient(resp(text='{"results": [', stop=stop), label_all)
    service = make_service(tmp_path, fake)
    api = make_app(small_store, service)
    body = {"seed_row": cl_rows[0], "rows": cl_rows[1:3]}
    r = api.post("/api/llm/relations", json=body)
    assert r.status_code == 502 and r.json()["detail"] == detail
    assert service.cache.count() == 0
    r2 = api.post("/api/llm/relations", json=body)          # 下一次重新呼叫，不讀到壞結果
    assert r2.status_code == 200 and r2.json()["source"] == "live"


def _http_req():
    return httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


@pytest.mark.parametrize("exc,status,detail", [
    (lambda: anthropic.RateLimitError("rate", response=httpx2.Response(429, request=_http_req()), body=None),
     503, "llm_rate_limited"),
    (lambda: anthropic.InternalServerError("boom", response=httpx2.Response(500, request=_http_req()), body=None),
     502, "llm_api_error"),
    (lambda: anthropic.APIConnectionError(request=_http_req()), 503, "llm_connection"),
    (lambda: anthropic.AuthenticationError("bad key", response=httpx2.Response(401, request=_http_req()), body=None),
     503, "llm_unavailable"),
])
def test_api_errors_mapped(tmp_path, small_store, cl_rows, exc, status, detail):
    fake = FakeClient(exc())
    service = make_service(tmp_path, fake)
    api = make_app(small_store, service)
    r = api.post("/api/llm/relations", json={"seed_row": cl_rows[0], "rows": cl_rows[1:3]})
    assert r.status_code == status and r.json()["detail"] == detail
    assert service.cache.count() == 0
    rec = json.loads((tmp_path / "llm_usage.jsonl").read_text().splitlines()[0])
    assert "error" in rec


# ---------------------------------------------------------------------------
# 沒有 key／離線
# ---------------------------------------------------------------------------
def test_no_key_returns_503(tmp_path, small_store, cl_rows, monkeypatch):
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", None)
    service = make_service(tmp_path)                     # 不注入 client
    assert not service.available()
    api = make_app(small_store, service)
    for path, body in [("/api/llm/relations", {"seed_row": cl_rows[0], "rows": cl_rows[1:3]}),
                       ("/api/llm/parse-query", {"text": "NLP after 2008"}),
                       ("/api/llm/related-work", {"seed_row": cl_rows[0], "rows": cl_rows[1:3]}),
                       ("/api/llm/shift", {"entity_id": "cs.CL", "year": 2008,
                                           "prev_rows": cl_rows[:2], "rows": cl_rows[2:4]})]:
        r = api.post(path, json=body)
        assert r.status_code == 503 and r.json() == {"detail": "llm_unavailable"}, path
    assert not (tmp_path / "llm_cache.sqlite").exists()


def test_offline_replays_cache(tmp_path, small_store, cl_rows, monkeypatch):
    fake = FakeClient(label_all)
    service = make_service(tmp_path, fake)
    api = make_app(small_store, service)
    body = {"seed_row": cl_rows[0], "rows": cl_rows[1:4]}
    live = api.post("/api/llm/relations", json=body).json()

    monkeypatch.setattr(config, "DEMO_OFFLINE", True)
    monkeypatch.setattr(config, "ANTHROPIC_API_KEY", None)
    replay = make_app(small_store, make_service(tmp_path)).post("/api/llm/relations", json=body)
    assert replay.status_code == 200 and replay.json()["source"] == "cache"
    assert replay.json()["results"] == live["results"]
    # 離線且未命中：503，且不呼叫 API
    miss = api.post("/api/llm/relations", json={"seed_row": cl_rows[0], "rows": cl_rows[4:6]})
    assert miss.status_code == 503 and len(fake.calls) == 1


# ---------------------------------------------------------------------------
# shift
# ---------------------------------------------------------------------------
def test_shift_renumbers_and_validates(tmp_path, small_store, cl_rows):
    prev, cur = cl_rows[:3], cl_rows[3:6]
    first = resp({"text": "Focus moved from A [1] to B [5] and C [12]."})      # 12 不存在
    second = resp({"text": "Focus moved from A [2] to B [5, 4]; also [2]."})
    fake = FakeClient(first, second)
    api = make_app(small_store, make_service(tmp_path, fake))
    r = api.post("/api/llm/shift", json={"entity_id": "cs.CL", "year": 2009, "prev_rows": prev, "rows": cur})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(fake.calls) == 2 and "[12]" in fake.calls[1]["messages"][2]["content"]
    assert fake.calls[0]["output_config"]["effort"] == "medium"
    # 依出現順序：2→1, 5→2, 4→3
    assert body["cited_rows"] == [prev[1], cur[1], cur[0]]
    assert body["summary"] == "Focus moved from A [1] to B [2, 3]; also [1]."
    assert set(body["cited_rows"]) <= set(prev + cur)
    assert body["source"] == "live"


def test_shift_drops_invalid_after_retry(tmp_path, small_store, cl_rows):
    prev, cur = cl_rows[:2], cl_rows[2:4]
    bad = resp({"text": "Shift from [1] to [3] and [40]."})
    fake = FakeClient(bad, bad)
    out = tasks.shift(make_service(tmp_path, fake), small_store, "cs.CL", 2009, prev, cur)
    assert out["summary"] == "Shift from [1] to [2] and."
    assert out["cited_rows"] == [prev[0], cur[0]]


# ---------------------------------------------------------------------------
# parse-query
# ---------------------------------------------------------------------------
def test_parse_query_valid(tmp_path, small_store):
    fake = FakeClient(resp({"entity_type": "category", "entity_id": "cs.CL", "year_from": 2008,
                            "year_to": None, "query_text": "attention  models"}))
    api = make_app(small_store, make_service(tmp_path, fake))
    r = api.post("/api/llm/parse-query", json={"text": "NLP attention work after 2007"})
    assert r.status_code == 200
    body = r.json()
    assert body["entity_id"] == "cs.CL" and body["entity_type"] == "category"
    assert body["year_from"] == 2008 and body["year_to"] is None and body["query_text"] == "attention models"
    assert body["source"] == "live"
    assert fake.calls[0]["output_config"]["effort"] == "low"
    assert "cs.CL" in fake.calls[0]["system"]          # vocab 放在 system prompt


def test_parse_query_rejects_unknown_label(tmp_path, small_store):
    bad = resp({"entity_type": "category", "entity_id": "cs.NLP", "year_from": 2015,
                "year_to": 2010, "query_text": "x"})
    fake = FakeClient(bad, bad)
    out = tasks.parse_query(make_service(tmp_path, fake), small_store, "nlp between 2010 and 2015")
    assert len(fake.calls) == 2 and "cs.NLP" in fake.calls[1]["messages"][2]["content"]
    assert out["entity_id"] is None and out["entity_type"] is None
    assert (out["year_from"], out["year_to"]) == (2010, 2015)


def test_parse_query_fixes_case_and_range(tmp_path, small_store):
    fake = FakeClient(resp({"entity_type": "category", "entity_id": "CS.cl", "year_from": 1900,
                            "year_to": 2009, "query_text": ""}),
                      resp({"entity_type": "category", "entity_id": "cs.cl", "year_from": None,
                            "year_to": 2009, "query_text": ""}))
    out = tasks.parse_query(make_service(tmp_path, fake), small_store, "old NLP until 2009")
    assert out["entity_id"] == "cs.CL" and out["entity_id"] in small_store.labels_vocab
    assert out["year_from"] is None and out["year_to"] == 2009


# ---------------------------------------------------------------------------
# related-work
# ---------------------------------------------------------------------------
def test_related_work_references(tmp_path, small_store, cl_rows):
    seed, rows = cl_rows[0], cl_rows[1:4]
    text = "Prior work [3] builds on [1]; others [2, 4] differ."
    fake = FakeClient(resp({"text": text}))
    api = make_app(small_store, make_service(tmp_path, fake))
    r = api.post("/api/llm/related-work", json={"seed_row": seed, "rows": rows})
    assert r.status_code == 200, r.text
    body = r.json()
    assert fake.calls[0]["output_config"]["effort"] == "medium"
    assert body["paragraph"] == "Prior work [1] builds on [2]; others [3, 4] differ."
    assert [x["n"] for x in body["references"]] == [1, 2, 3, 4]
    assert [x["row"] for x in body["references"]] == [rows[1], seed, rows[0], rows[2]]
    for ref in body["references"]:
        p = small_store.paper(ref["row"])
        assert p["arxiv_id"] in ref["citation"] and p["v1"][:4] in ref["citation"]
    assert body["source"] == "live"


# ---------------------------------------------------------------------------
# 參數檢查
# ---------------------------------------------------------------------------
def test_request_validation(tmp_path, small_store, cl_rows):
    fake = FakeClient()
    api = make_app(small_store, make_service(tmp_path, fake))
    assert api.post("/api/llm/relations", json={"seed_row": cl_rows[0], "rows": [10**9]}).status_code == 404
    too_many = list(range(tasks.MAX_RELATION_ROWS + 1))
    assert api.post("/api/llm/relations", json={"seed_row": 0, "rows": too_many}).status_code == 422
    assert api.post("/api/llm/relations", json={"seed_row": cl_rows[0], "rows": [cl_rows[0]]}).status_code == 422
    assert api.post("/api/llm/parse-query", json={"text": "   "}).status_code == 422
    assert api.post("/api/llm/related-work", json={"seed_row": 0, "rows": [1], "lang": "fr"}).status_code == 422
    assert fake.calls == []

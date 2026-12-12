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


def test_timeout_and_retries_are_bounded():
    """demo 現場的最壞等待要有上限：單次逾時不超過 60 秒、SDK 重試不超過 1 次（一次請求最壞 2 × 逾時）。"""
    from app.backend.llm import service as svc
    assert svc.API_TIMEOUT_S <= 60 and svc.API_MAX_RETRIES <= 1
    assert svc.API_TIMEOUT_S * (1 + svc.API_MAX_RETRIES) <= 120


def test_timeout_maps_to_transient_connection_error(tmp_path, small_store, cl_rows):
    """SDK 逾時（APITimeoutError 是 APIConnectionError 的子類別）回 503 llm_connection，不是 llm_unavailable。"""
    fake = FakeClient(anthropic.APITimeoutError(request=_http_req()))
    api = make_app(small_store, make_service(tmp_path, fake))
    r = api.post("/api/llm/relations", json={"seed_row": cl_rows[0], "rows": cl_rows[1:3]})
    assert r.status_code == 503 and r.json()["detail"] == "llm_connection"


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
# shift（轉變卡，v2）
# ---------------------------------------------------------------------------
def card(headline="從 A 轉向 B", before=(("A 方法", [1]),), after=(("B 模型", [3]),), continuing=()):
    """組一個轉變卡回應；各邊是 (point, cites) 的序列。"""
    pts = lambda xs: [{"point": p, "cites": list(c)} for p, c in xs]
    return resp({"headline": headline, "before": pts(before), "after": pts(after), "continuing": pts(continuing)})


def walk_schema(node):
    """走過 JSON schema 的所有 dict 節點。"""
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk_schema(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk_schema(v)


@pytest.mark.parametrize("schema", [tasks.SHIFT_SCHEMA, tasks.RW_SCHEMA, tasks.RELATIONS_SCHEMA, tasks.PARSE_SCHEMA])
def test_schemas_use_supported_features_only(schema):
    """結構化輸出不支援 minItems／maxItems／maxLength 等限制（messages.create 不會幫忙拿掉）；物件都要封閉。"""
    banned = {"minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum", "multipleOf", "pattern"}
    for node in walk_schema(schema):
        assert not banned & set(node), node
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])


def test_text_units_and_clip():
    assert tasks.text_units("從詞彙資源轉向分散式詞向量") == 13
    assert tasks.text_units("以 Transformer 預訓練語言模型取代 RNN") == 12          # 英文詞各算 1
    assert tasks.text_units("GPT-3.5, word2vec and pre-training.") == 4
    # 標點不算：中日韓區段裡的 、「」・ 和全形 ，（） 一致
    assert tasks.text_units("「BERT」、「GPT」與 ELMo 比較") == tasks.text_units("（BERT），（GPT）與 ELMo 比較") == 6
    assert tasks.text_units("cs.CL・2013。") == 2 and tasks.text_units("〇々カタ한국") == 6
    assert tasks.clip_units("從詞彙資源轉向分散式詞向量", 5) == "從詞彙資源…"
    assert tasks.clip_units("短標題", 5) == "短標題"
    assert tasks.clean_text("  以 WordNet [1, 2] 計算語意距離。 ") == "以 WordNet 計算語意距離"


def test_shift_card_renumbers_and_validates(tmp_path, small_store, cl_rows):
    prev, cur = cl_rows[:3], cl_rows[3:6]               # 編號：前一年 1..3、當年 4..6
    first = card(before=[("A 方法", [2]), ("舊資料集", [5])],          # 5 是當年的論文，不能放 before
                 after=[("B 模型", [12])])                               # 12 不存在 → after 變空
    second = card(before=[("A 方法 [2]", [2, 1]), ("C 任務。", [3])],
                  after=[("B 模型", [5, 4]), ("D 資料", [6])],
                  continuing=[("翻譯仍是主要應用", [1, 4])])
    fake = FakeClient(first, second)
    api = make_app(small_store, make_service(tmp_path, fake))
    r = api.post("/api/llm/shift", json={"entity_id": "cs.CL", "year": 2009, "prev_year": 2008,
                                         "prev_rows": prev, "rows": cur})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(fake.calls) == 2
    feedback = fake.calls[1]["messages"][2]["content"]
    assert "[5]" in feedback and "[12]" in feedback and "`before`" in feedback
    kw = fake.calls[0]
    assert kw["output_config"]["effort"] == "medium"
    assert kw["output_config"]["format"] == {"type": "json_schema", "schema": tasks.SHIFT_SCHEMA}
    # 依 before → after → continuing 第一次出現的順序：2→1, 1→2, 3→3, 5→4, 4→5, 6→6
    assert body["headline"] == "從 A 轉向 B"
    assert body["before"] == [{"point": "A 方法", "cites": [1, 2]}, {"point": "C 任務", "cites": [3]}]
    assert body["after"] == [{"point": "B 模型", "cites": [4, 5]}, {"point": "D 資料", "cites": [6]}]
    assert body["continuing"] == [{"point": "翻譯仍是主要應用", "cites": [2, 5]}]
    assert body["cited_rows"] == [prev[1], prev[0], prev[2], cur[1], cur[0], cur[2]]
    assert body["summary"] == ("從 A 轉向 B\n2008 年：A 方法 [1, 2]；C 任務 [3]\n"
                               "2009 年：B 模型 [4, 5]；D 資料 [6]\n延續：翻譯仍是主要應用 [2, 5]")
    assert (body["prev_year"], body["year"]) == (2008, 2009)
    assert body["source"] == "live" and body["model"] == "claude-opus-5-5"
    # 每點至少一個合法引用；before 只引前一年、after 只引當年
    rows_of = lambda pts: {body["cited_rows"][k - 1] for p in pts for k in p["cites"]}
    assert rows_of(body["before"]) <= set(prev) and rows_of(body["after"]) <= set(cur)


def test_shift_drops_invalid_points_after_retry(tmp_path, small_store, cl_rows):
    prev, cur = cl_rows[:2], cl_rows[2:4]               # 前一年 1..2、當年 3..4
    long_headline = "從" + "很長的標題文字" * 6            # 43 字
    bad = card(headline=long_headline,
               before=[("好的舊重心", [1]), ("只引當年", [3]), ("太長" * 25, [1]),
                       ("第二個好點", [2, 9]), ("第三個好點", [1]), ("第四個好點", [2])],
               after=[("新重心", [4, 1])],
               continuing=[("延續一", [1]), ("延續二", [3])])
    fake = FakeClient(bad, bad)
    out = tasks.shift(make_service(tmp_path, fake), small_store, "cs.CL", 2009, prev, cur, prev_year=2008)
    assert len(fake.calls) == 2
    feedback = fake.calls[1]["messages"][2]["content"]
    for s in ("headline is too long", "has 6 points", "`before` point 3 is too long", "[3]", "[9]", "`continuing` has 2"):
        assert s in feedback, s
    assert tasks.text_units(out["headline"]) == tasks.SHIFT_HEADLINE_MAX and out["headline"].endswith("…")
    assert out["before"] == [{"point": "好的舊重心", "cites": [1]}, {"point": "第二個好點", "cites": [2]},
                             {"point": "第三個好點", "cites": [1]}]
    assert out["after"] == [{"point": "新重心", "cites": [3]}]
    assert out["continuing"] == [{"point": "延續一", "cites": [1]}]
    assert out["cited_rows"] == [prev[0], prev[1], cur[1]]


def test_shift_empty_side_is_invalid_output(tmp_path, small_store, cl_rows):
    bad = card(before=[("舊", [1])], after=[("新但引了前一年", [1])])   # after 沒有合法的點
    fake = FakeClient(bad, bad)
    service = make_service(tmp_path, fake)
    api = make_app(small_store, service)
    r = api.post("/api/llm/shift", json={"entity_id": "cs.CL", "year": 2009,
                                         "prev_rows": cl_rows[:2], "rows": cl_rows[2:4]})
    assert r.status_code == 502 and r.json()["detail"] == "llm_invalid_output"
    assert len(fake.calls) == 2 and service.cache.count() == 0


def test_shift_terms_hint_prompt_and_cache_key(tmp_path, small_store, cl_rows, monkeypatch):
    fake = FakeClient(card(), card())
    service = make_service(tmp_path, fake)
    api = make_app(small_store, service)
    base = {"entity_id": "cs.CL", "year": 2019, "prev_year": 2018, "prev_rows": cl_rows[:2], "rows": cl_rows[2:4]}
    terms = {"down": ["recurrent", " <b>lstm</b> ", "recurrent"], "up": ["transformer", "bert"]}

    r = api.post("/api/llm/shift", json={**base, "terms": terms})
    assert r.status_code == 200, r.text
    prompt = fake.calls[0]["messages"][0]["content"]
    assert "<terms>" in prompt and "noisy" in prompt and "<b>" not in prompt
    assert "more prominent in 2018: recurrent, b lstm /b\n" in prompt
    assert "more prominent in 2019: transformer, bert\n" in prompt
    # 同樣的 terms：快取命中
    assert api.post("/api/llm/shift", json={**base, "terms": terms}).json()["source"] == "cache"
    # 沒有 terms：不同的快取鍵、prompt 不含提示
    r2 = api.post("/api/llm/shift", json={**base, "terms": None})
    assert r2.json()["source"] == "live" and len(fake.calls) == 2
    assert "<terms>" not in fake.calls[1]["messages"][0]["content"]
    # 兩邊都空的 terms 等同沒有 terms
    assert api.post("/api/llm/shift", json={**base, "terms": {"down": [], "up": []}}).json()["source"] == "cache"
    assert api.post("/api/llm/shift", json=base).json()["source"] == "cache"
    assert len(fake.calls) == 2

    # 離線重播（demo 路徑）：同樣的請求只讀快取
    monkeypatch.setattr(config, "DEMO_OFFLINE", True)
    replay = make_app(small_store, make_service(tmp_path)).post("/api/llm/shift", json={**base, "terms": terms})
    assert replay.status_code == 200 and replay.json()["source"] == "cache"
    assert replay.json()["before"] == r.json()["before"]


def test_shift_terms_validation(tmp_path, small_store, cl_rows):
    fake = FakeClient()
    api = make_app(small_store, make_service(tmp_path, fake))
    base = {"entity_id": "cs.CL", "year": 2019, "prev_rows": cl_rows[:2], "rows": cl_rows[2:4]}
    for terms in ({"down": [f"w{i}" for i in range(tasks.MAX_TERMS + 1)], "up": []},
                  {"down": [], "up": ["x" * (tasks.MAX_TERM_LEN + 1)]},
                  {"down": "recurrent", "up": []}):
        assert api.post("/api/llm/shift", json={**base, "terms": terms}).status_code == 422, terms
    assert fake.calls == []


def test_prompt_versions_per_task(tmp_path, small_store, cl_rows):
    """shift 與 related-work 改 v2；relations 與 parse-query 維持 v1，既有快取（鍵完全不變）繼續命中。"""
    assert (tasks.RELATIONS_PROMPT_VERSION, tasks.PARSE_PROMPT_VERSION) == ("v1", "v1")
    assert (tasks.SHIFT_PROMPT_VERSION, tasks.RW_PROMPT_VERSION) == ("v2", "v2")
    service = make_service(tmp_path, FakeClient())       # 呼叫 API 就會失敗
    seed, rows = cl_rows[0], cl_rows[1:3]
    old_rel = {"v": "v1", "seed_row": seed, "rows": rows, "lang": "zh-TW"}
    service.cache.put(cache_key("relations", service.model, old_rel), "relations", service.model, old_rel,
                      {"results": []})
    assert tasks.relations(service, small_store, seed, rows)["source"] == "cache"
    old_pq = {"v": "v1", "text": "NLP after 2008", "vocab_n": len(small_store.labels_vocab)}
    service.cache.put(cache_key("parse-query", service.model, old_pq), "parse-query", service.model, old_pq,
                      {"entity_type": None, "entity_id": None, "year_from": 2009, "year_to": None, "query_text": ""})
    assert tasks.parse_query(service, small_store, "NLP  after 2008")["source"] == "cache"
    assert tasks.shift_task(small_store, "cs.CL", 2009, cl_rows[:2], cl_rows[2:4]).cache_input["v"] == "v2"
    assert tasks.related_work_task(small_store, seed, rows).cache_input["v"] == "v2"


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
# related-work（v2：多 groups）
# ---------------------------------------------------------------------------
def rw(text, groups=None):
    return resp({"text": text, **({"groups": groups} if groups is not None else {})})


def test_related_work_references_and_groups(tmp_path, small_store, cl_rows):
    seed, rows = cl_rows[0], cl_rows[1:4]               # 種子 1、選取 2..4
    text = "Prior work [3] builds on [1]; others [2, 4] differ."
    groups = [{"name": "Embedding methods", "cites": [3, 1]}, {"name": "Other tasks", "cites": [4, 2]}]
    fake = FakeClient(rw(text, groups))
    api = make_app(small_store, make_service(tmp_path, fake))
    r = api.post("/api/llm/related-work", json={"seed_row": seed, "rows": rows})
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(fake.calls) == 1
    assert fake.calls[0]["output_config"]["effort"] == "medium"
    assert fake.calls[0]["output_config"]["format"]["schema"] == tasks.RW_SCHEMA
    assert "`groups`" in fake.calls[0]["messages"][0]["content"]
    assert body["paragraph"] == "Prior work [1] builds on [2]; others [3, 4] differ."
    assert [x["n"] for x in body["references"]] == [1, 2, 3, 4]
    assert [x["row"] for x in body["references"]] == [rows[1], seed, rows[0], rows[2]]
    for ref in body["references"]:
        p = small_store.paper(ref["row"])
        assert p["arxiv_id"] in ref["citation"] and p["v1"][:4] in ref["citation"]
    # groups 用 references[].n 的編號
    assert body["groups"] == [{"name": "Embedding methods", "cites": [1, 2]}, {"name": "Other tasks", "cites": [3, 4]}]
    assert body["source"] == "live"


def test_related_work_groups_cleaned_after_retry(tmp_path, small_store, cl_rows):
    seed, rows = cl_rows[0], cl_rows[1:4]
    text = "Prior work [3] builds on [1] and [2]."          # 4 沒被引用；對應 3→1, 1→2, 2→3
    long_name = "word " * 25
    groups = [{"name": "A", "cites": [3, 9]},            # 9 不存在
              {"name": "B", "cites": [3, 2]},            # 3 重複
              {"name": "C", "cites": [4]},               # 段落沒引用 4 → 整組丟掉
              {"name": long_name, "cites": [1]},         # 名稱太長 → 截斷
              {"name": "E", "cites": [2]}]               # 2 重複 → 整組丟掉；而且共 5 組
    bad = rw(text, groups)
    fake = FakeClient(bad, bad)
    out = tasks.related_work(make_service(tmp_path, fake), small_store, seed, rows)
    assert len(fake.calls) == 2
    feedback = fake.calls[1]["messages"][2]["content"]
    for s in ("got 5", "[9]", "does not cite", "repeats papers [3]", "name is too long"):
        assert s in feedback, s
    assert out["paragraph"] == "Prior work [1] builds on [2] and [3]."
    assert [g["cites"] for g in out["groups"]] == [[1], [3], [2]]
    assert [g["name"] for g in out["groups"]][:2] == ["A", "B"]
    assert out["groups"][2]["name"].endswith("…")
    assert tasks.text_units(out["groups"][2]["name"]) == tasks.RW_GROUP_NAME_MAX
    # 每篇最多一組
    flat = [n for g in out["groups"] for n in g["cites"]]
    assert len(flat) == len(set(flat))


def test_related_work_single_group_dropped(tmp_path, small_store, cl_rows):
    seed, rows = cl_rows[0], cl_rows[1:3]
    bad = rw("A [2] and B [3].", [{"name": "Everything", "cites": [2, 3]}])
    fake = FakeClient(bad, bad)
    out = tasks.related_work(make_service(tmp_path, fake), small_store, seed, rows)
    assert len(fake.calls) == 2 and "got 1" in fake.calls[1]["messages"][2]["content"]
    assert out["groups"] == [] and out["paragraph"] == "A [1] and B [2]."


def test_related_work_without_groups_field(tmp_path, small_store, cl_rows):
    """沒有 groups 欄位（v1 格式）時不重試，groups 為空清單。"""
    seed, rows = cl_rows[0], cl_rows[1:3]
    fake = FakeClient(rw("A [2] and B [3]."))
    out = tasks.related_work(make_service(tmp_path, fake), small_store, seed, rows)
    assert len(fake.calls) == 1 and out["groups"] == []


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

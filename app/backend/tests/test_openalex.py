"""WP5 OpenAlex 離線表的單元測試：暫存 SQLite + httpx.MockTransport，不連網。

執行：.venv/bin/python -m pytest app/backend/tests/test_openalex.py -q
"""
import asyncio
import json
import shutil
import time
from pathlib import Path

import httpx
import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[3]
SMALL_DATA = REPO / "Dataset" / "arxiv_small"
SMALL_CACHE = REPO / "app" / "data_cache_small"
LINKED = ("v1_ts.npy", "first_label.npy", "arxiv_ids.txt",
          "labels_vocab.json", "labels_indptr.npy", "labels_rows.npy")
FAKE_KEY = "test-key-should-never-be-printed"


@pytest.fixture
def oa(tmp_path, monkeypatch):
    """小型資料 + 暫存的 DATA_CACHE_DIR（連結小型衍生資料，SQLite 寫在暫存目錄）。"""
    if not all((SMALL_CACHE / f).exists() for f in LINKED):
        pytest.skip("app/data_cache_small not prepared")
    monkeypatch.setenv("ARXIV_DATA_DIR", str(SMALL_DATA))
    monkeypatch.setenv("DATA_CACHE_DIR", str(SMALL_CACHE))
    from app.backend import config
    from app.backend.openalex import common, crawler, report, store
    cdir = tmp_path / "cache"
    cdir.mkdir()
    for f in LINKED:
        try:
            (cdir / f).symlink_to(SMALL_CACHE / f)
        except OSError:                 # Windows 未開開發人員模式時不能建 symlink，改複製
            shutil.copy2(SMALL_CACHE / f, cdir / f)
    monkeypatch.setattr(config, "DATA_CACHE_DIR", cdir)
    monkeypatch.setattr(store, "BACKGROUND_REFRESH", False)     # 快照過期時同步重建，結果可預期
    store.reset_cache()
    yield type("OA", (), {"config": config, "common": common, "crawler": crawler,
                          "store": store, "report": report, "dir": cdir,
                          "db": cdir / common.DB_NAME,
                          "ids": common.load_arxiv_ids(cdir)})
    store.reset_cache()


def work_json(aid: str, *, cbc=5, oa_pct=0.5, refs=(), authors=(("A1", "Ann"),), doi=None):
    return {
        "id": f"https://openalex.org/W{abs(hash(aid)) % 10**9}",
        "doi": doi or f"https://doi.org/10.48550/arxiv.{aid}",
        "publication_year": 2020, "type": "preprint", "cited_by_count": cbc,
        "citation_normalized_percentile": None if oa_pct is None else
        {"value": oa_pct, "is_in_top_1_percent": False, "is_in_top_10_percent": False},
        "authorships": [{"author": {"id": f"https://openalex.org/{i}", "display_name": n}}
                        for i, n in authors],
        "referenced_works": [f"https://openalex.org/{w}" for w in refs],
    }


def aid_of(request: httpx.Request) -> str:
    return request.url.path.split("doi:10.48550/arXiv.", 1)[1]


def run_crawl(oa, rows, handler, **kw):
    kw.setdefault("rps", 1000)
    kw.setdefault("backoff_base", 0.0)
    kw.setdefault("log", lambda m: None)
    return asyncio.run(oa.crawler.crawl(rows, db_path=oa.db, arxiv_ids=oa.ids,
                                        transport=httpx.MockTransport(handler), **kw))


def ok_resp(request, **kw):
    return httpx.Response(200, json=work_json(aid_of(request), **kw),
                          headers={"x-ratelimit-cost-usd": "0"})


def insert(oa, recs):
    """直接寫入 works（store 測試用）。recs: (row, status, openalex_id, cbc, oa_pct, refs)。"""
    con = oa.common.open_rw(oa.db)
    con.executemany(
        "INSERT OR REPLACE INTO works(row, arxiv_id, status, openalex_id, cited_by_count, "
        "oa_percentile, authors_json, refs_json) VALUES (?,?,?,?,?,?,?,?)",
        [(r, oa.ids[r], st, wid, cbc, pct, "[]", json.dumps(list(refs)))
         for r, st, wid, cbc, pct, refs in recs])
    con.commit()
    con.close()
    oa.store.reset_cache()


def complete_groups(oa, rows):
    """把 rows 所屬「v1 年 × first_label」組中其餘還沒有紀錄的列寫成 not_found，讓組的抓取覆蓋率 = 1。

    百分位保護：覆蓋率 < COVERAGE_MIN 的組不算百分位；not_found 算進覆蓋率、不進母體。
    """
    key = oa.store._group_keys()
    groups = np.unique(key[np.asarray(rows, dtype=np.int64)])
    members = np.flatnonzero(np.isin(key, groups[groups >= 0]))
    con = oa.common.open_rw(oa.db)
    con.executemany("INSERT OR IGNORE INTO works(row, arxiv_id, status) VALUES (?,?,?)",
                    [(int(r), oa.ids[r], "not_found") for r in members])
    con.commit()
    con.close()
    oa.store.reset_cache()


# ---------------- crawler ----------------

def test_parse_work_strips_prefixes():
    from app.backend.openalex.crawler import parse_work
    w = parse_work(work_json("1301.3781", cbc=7, oa_pct=None, refs=("W1", "W2"),
                             authors=(("A9", "Tomas"),)))
    assert w["openalex_id"].startswith("W") and w["doi"] == "10.48550/arxiv.1301.3781"
    assert w["cited_by_count"] == 7 and w["oa_percentile"] is None
    assert json.loads(w["authors_json"]) == [{"id": "A9", "name": "Tomas"}]
    assert json.loads(w["refs_json"]) == ["W1", "W2"]


def test_crawl_statuses_fields_and_params(oa):
    seen = []

    def handler(request):
        seen.append(request)
        aid = aid_of(request)
        if aid == oa.ids[1]:
            return httpx.Response(404, json={"error": "Not Found"}, headers={"x-ratelimit-cost-usd": "0"})
        if aid == oa.ids[2]:
            return httpx.Response(400, json={"error": "bad"})
        return ok_resp(request, cbc=11, oa_pct=0.25, refs=("W5",))

    stats = run_crawl(oa, [0, 1, 2, 3, 3], handler, api_key=FAKE_KEY, mailto="x@example.org")
    assert (stats["ok"], stats["not_found"], stats["error"]) == (2, 1, 1)
    q = seen[0].url.params
    assert q["api_key"] == FAKE_KEY and q["mailto"] == "x@example.org"
    assert "cited_by_count" in q["select"] and "referenced_works" in q["select"]
    assert all("/works/doi:10.48550/arXiv." in r.url.path for r in seen)
    assert not any("/works/arxiv:" in str(r.url) for r in seen)

    w = oa.store.get_work(0)
    assert w["status"] == "ok" and w["arxiv_id"] == oa.ids[0]
    assert w["cited_by_count"] == 11 and w["oa_percentile"] == 0.25
    assert w["refs"] == ["W5"] and w["authors"] == [{"id": "A1", "name": "Ann"}]
    assert oa.store.get_work(1)["status"] == "not_found"
    assert oa.store.get_work(2)["status"] == "error"


def test_crawl_is_resumable(oa):
    calls = []

    def handler(request):
        calls.append(aid_of(request))
        if aid_of(request) == oa.ids[1]:
            return httpx.Response(404, headers={"x-ratelimit-cost-usd": "0"})
        if aid_of(request) == oa.ids[2] and calls.count(oa.ids[2]) == 1:
            return httpx.Response(403)            # 第一次失敗 → error，下次重抓
        return ok_resp(request)

    run_crawl(oa, [0, 1, 2], handler)
    assert len(calls) == 3
    stats = run_crawl(oa, [0, 1, 2, 3], handler)
    assert sorted(calls[3:]) == sorted([oa.ids[2], oa.ids[3]])
    assert stats["skipped"] == 2 and stats["ok"] == 2
    assert oa.store.get_work(2)["status"] == "ok"


def test_limit_applies_to_pending(oa):
    stats = run_crawl(oa, np.arange(10), ok_resp, limit=4)
    assert stats["done"] == 4
    stats = run_crawl(oa, np.arange(10), ok_resp, limit=4)
    assert stats["skipped"] == 4 and stats["done"] == 4


def test_backoff_retries_429_and_5xx(oa):
    n = {"x": 0}

    def handler(request):
        n["x"] += 1
        if n["x"] == 1:
            return httpx.Response(429, headers={"retry-after": "0"})
        if n["x"] == 2:
            return httpx.Response(503)
        return ok_resp(request)

    stats = run_crawl(oa, [5], handler)
    assert stats["ok"] == 1 and stats["retries"] == 2 and n["x"] == 3


def test_persistent_5xx_becomes_error_after_max_retries(oa):
    n = {"x": 0}

    def handler(request):
        n["x"] += 1
        return httpx.Response(500)

    stats = run_crawl(oa, [5], handler, max_retries=3)
    assert stats["error"] == 1 and n["x"] == 4
    assert oa.store.get_work(5)["status"] == "error"


def test_transport_error_message_never_logged(oa):
    lines = []

    def handler(request):
        raise httpx.ConnectError(f"boom {request.url}")

    stats = run_crawl(oa, [0, 1], handler, api_key=FAKE_KEY, max_retries=1,
                      progress_every=1, log=lines.append)
    assert stats["error"] == 2 and stats["last_error"] == "ConnectError"
    assert lines and not any(FAKE_KEY in line for line in lines)
    assert FAKE_KEY not in json.dumps(stats)


def test_paid_request_aborts_and_keeps_earlier_results(oa):
    def handler(request):
        if aid_of(request) == oa.ids[3]:
            return httpx.Response(200, json=work_json(oa.ids[3]),
                                  headers={"x-ratelimit-cost-usd": "0.0001"})
        return ok_resp(request)

    with pytest.raises(oa.crawler.CostError, match="cost"):
        run_crawl(oa, [0, 1, 2, 3, 4, 5], handler, concurrency=1, batch_size=1000)
    assert oa.store.get_work(0)["status"] == "ok"
    assert oa.store.get_work(3) is None             # 付費的那筆不寫入


def test_missing_cost_header_aborts(oa):
    def handler(request):
        return httpx.Response(200, json=work_json(aid_of(request)))

    with pytest.raises(oa.crawler.CostError, match="missing"):
        run_crawl(oa, np.arange(5), handler, max_missing_cost_header=2, concurrency=1)


def test_cli_cost_abort_exit_code(oa, monkeypatch, capsys):
    async def fake_crawl(*a, **k):
        raise oa.crawler.CostError("request cost 0.0001 USD")

    monkeypatch.setattr(oa.crawler, "crawl", fake_crawl)
    assert oa.crawler.main(["--label", "cs.CL", "--limit", "1"]) == 2
    assert "ABORTED" in capsys.readouterr().err


def test_rate_limiter_spacing():
    from app.backend.openalex.crawler import RateLimiter

    async def go():
        lim = RateLimiter(50)
        t = time.monotonic()
        await asyncio.gather(*(lim.acquire() for _ in range(11)))
        return time.monotonic() - t

    assert asyncio.run(go()) >= 0.19            # 11 次、間隔 20 ms → 至少 200 ms（留誤差）


def test_row_loaders(oa, tmp_path):
    np.save(tmp_path / "r.npy", np.array([3, 1, 2], dtype=np.int32))
    (tmp_path / "r.txt").write_text("3 1\n2\n")
    assert oa.common.load_rows_file(tmp_path / "r.npy").tolist() == [3, 1, 2]
    assert oa.common.load_rows_file(tmp_path / "r.txt").tolist() == [3, 1, 2]
    rows = oa.common.load_label_rows("cs.CL", oa.dir)
    assert len(rows) > 0 and np.all(np.diff(rows) > 0)
    with pytest.raises(KeyError):
        oa.common.load_label_rows("no.such", oa.dir)


# ---------------- store ----------------

def test_store_without_table_returns_empty(oa):
    assert not oa.db.exists()
    assert oa.store.get_work(0) is None
    assert oa.store.coverage([0, 1]) == 0.0
    assert oa.store.coverage([]) == 0.0
    assert oa.store.importance([0]) == {0: {"cited_by_count": None, "percentile": None,
                                             "openalex_percentile": None, "source": "none"}}
    assert oa.store.citation_evidence(0, [1]) == {1: {"cites_seed": None, "cited_by_seed": None}}
    assert not oa.db.exists()                       # 唯讀函式不會建立空檔
    oa.common.open_rw(oa.db).close()                # 有表、沒資料
    assert oa.store.importance([0])[0]["source"] == "none"


def _group(oa, min_size):
    """在小型資料找一個至少 min_size 篇的「v1 年 × first_label」組與一個太小的組。"""
    key = oa.store._group_keys()
    vals, counts = np.unique(key[key >= 0], return_counts=True)
    big = vals[counts >= min_size][0]
    small = vals[(counts >= 3) & (counts < oa.store.MIN_POPULATION)][0]
    return np.flatnonzero(key == big)[:min_size], np.flatnonzero(key == small)[:3]


def test_importance_percentile_within_group(oa):
    big, small = _group(oa, 40)
    recs = [(int(r), "ok", f"W{r}", i, 0.9 if i == 39 else None, ()) for i, r in enumerate(big)]
    recs += [(int(r), "ok", f"W{r}", 5, None, ()) for r in small]
    insert(oa, recs)
    complete_groups(oa, np.concatenate([big, small]))
    imp = oa.store.importance(np.concatenate([big[[0, 20, 39]], small[:1]]))
    top = imp[int(big[39])]
    assert top["source"] == "openalex" and top["cited_by_count"] == 39
    assert top["percentile"] == pytest.approx(39.5 / 40)
    assert top["openalex_percentile"] == 0.9 and top["group_coverage"] == 1.0
    assert imp[int(big[0])]["percentile"] == pytest.approx(0.5 / 40)
    assert imp[int(big[20])]["percentile"] == pytest.approx(20.5 / 40)
    assert imp[int(small[0])]["percentile"] is None and imp[int(small[0])]["cited_by_count"] == 5


def test_importance_ties_and_non_ok_rows(oa):
    big, _ = _group(oa, 40)
    recs = [(int(r), "ok", f"W{r}", 3, None, ()) for r in big[:39]]
    recs.append((int(big[39]), "not_found", None, None, None, ()))
    insert(oa, recs)
    complete_groups(oa, big)
    imp = oa.store.importance([int(big[0]), int(big[39])])
    assert imp[int(big[0])]["percentile"] == pytest.approx(0.5)   # 母體 39 篇全部同分 → 中位排名 0.5
    assert imp[int(big[39])] == {"cited_by_count": None, "percentile": None,
                                 "openalex_percentile": None, "source": "none"}


def test_citation_counts_per_row(oa):
    """快照另存每列被引數（搜尋的先驗用）：ok 列為被引數，not_found 與未抓的列為 -1。"""
    assert oa.store.citation_counts() is None                     # 還沒有資料
    big, _ = _group(oa, 40)
    insert(oa, [(int(big[0]), "ok", "W0", 7, None, ()), (int(big[1]), "ok", "W1", 0, None, ()),
                (int(big[2]), "not_found", None, None, None, ())])
    oa.store.reset_cache()
    c = oa.store.citation_counts()
    assert c is not None and c.dtype == np.int32 and len(c) == len(oa.ids)
    assert c[big[0]] == 7 and c[big[1]] == 0 and c[big[2]] == -1 and c[big[3]] == -1


def test_importance_cache_refresh(oa):
    big, _ = _group(oa, 40)
    insert(oa, [(int(r), "ok", f"W{r}", i, None, ()) for i, r in enumerate(big[:20])])
    complete_groups(oa, big)
    assert oa.store.importance([int(big[0])])[int(big[0])]["percentile"] is None   # 20 < 30
    con = oa.common.open_rw(oa.db)
    con.executemany("INSERT OR REPLACE INTO works(row, status, openalex_id, cited_by_count) VALUES (?,?,?,?)",
                    [(int(r), "ok", f"W{r}", 100) for r in big[20:40]])
    con.commit()
    con.close()
    oa.store._groups["built"] = -1e9                # 模擬超過 REFRESH_SECONDS
    assert oa.store.importance([int(big[0])])[int(big[0])]["percentile"] == pytest.approx(0.5 / 40)


def test_citation_evidence(oa):
    insert(oa, [
        (10, "ok", "W10", 1, None, ("W11",)),       # 種子引用 W11
        (11, "ok", "W11", 1, None, ()),             # 參考文獻空 → cites_seed 未知
        (12, "ok", "W12", 1, None, ("W10", "W9")),  # 引用種子
        (13, "ok", "W13", 1, None, ("W9",)),        # 無關
        (14, "not_found", None, None, None, ()),
    ])
    ev = oa.store.citation_evidence(10, [11, 12, 13, 14, 15])
    assert ev[11] == {"cites_seed": None, "cited_by_seed": True}
    assert ev[12] == {"cites_seed": True, "cited_by_seed": False}
    assert ev[13] == {"cites_seed": False, "cited_by_seed": False}
    assert ev[14] == ev[15] == {"cites_seed": None, "cited_by_seed": None}
    assert all(v == {"cites_seed": None, "cited_by_seed": None}
               for v in oa.store.citation_evidence(14, [10, 12]).values())


def test_coverage_and_report(oa):
    insert(oa, [(0, "ok", "W0", 1, None, ()), (1, "ok", "W1", 2, 0.3, ("W0",)),
                (2, "not_found", None, None, None, ()), (3, "error", None, None, None, ())])
    assert oa.store.coverage([0, 1, 2, 3, 4]) == pytest.approx(0.4)
    assert oa.store.coverage(np.array([0, 0])) == 1.0
    rep = oa.report.summarize(np.arange(5))
    assert rep["population"] == 5 and rep["attempted"] == 4 and rep["not_attempted"] == 1
    assert rep["status"] == {"ok": 2, "not_found": 1, "error": 1}
    assert rep["coverage_ok"] == 0.4 and rep["coverage_ok_among_attempted"] == 0.5
    assert rep["ok_with_openalex_percentile_null"] == 0.5
    assert rep["ok_with_empty_refs"] == 0.5
    assert oa.report.summarize()["population"] == 4

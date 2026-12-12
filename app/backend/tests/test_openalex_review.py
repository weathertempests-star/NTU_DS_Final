"""WP5 OpenAlex 離線表的審查用對抗測試（補 test_openalex.py 沒涵蓋的邊界）。

全部用小型資料 + 暫存 SQLite + httpx.MockTransport；另外用 autouse fixture 擋掉 socket 連線，
任何測試若真的連網會直接失敗。

執行：.venv/bin/python -m pytest app/backend/tests/test_openalex_review.py -q
"""
import json
import logging
import socket

import httpx
import numpy as np
import pytest

from app.backend.tests.test_openalex import (FAKE_KEY, aid_of, complete_groups, insert,  # noqa: F401
                                             ok_resp, oa, run_crawl, work_json)


LOOPBACK = ("127.0.0.1", "::1")   # Windows 的 asyncio 事件迴圈用本機 socketpair 建立自我管道


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """禁止真正的對外網路連線（MockTransport 不會走到 socket；只放行本機 loopback）。"""
    real_connect = socket.socket.connect

    def boom(*a, **k):
        raise AssertionError("unit test tried to open a network connection")

    def connect(self, addr, *a, **k):
        if isinstance(addr, tuple) and addr and addr[0] in LOOPBACK:
            return real_connect(self, addr, *a, **k)
        boom()
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", boom)
    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket, "getaddrinfo", boom)


def _key_groups(oa):
    key = oa.store._group_keys()
    vals, counts = np.unique(key[key >= 0], return_counts=True)
    return key, vals, counts


# ---------------- store：percentile 邊界 ----------------

def test_percentile_population_boundary_exactly_min(oa):
    """母體剛好 MIN_POPULATION 篇要有值，少一篇要是 None（>= 而不是 >）。"""
    m = oa.store.MIN_POPULATION
    key, vals, counts = _key_groups(oa)
    g = vals[counts >= m][0]
    rows = np.flatnonzero(key == g)[:m]
    insert(oa, [(int(r), "ok", f"W{r}", i, None, ()) for i, r in enumerate(rows[:m - 1])])
    complete_groups(oa, rows)
    assert oa.store.importance([int(rows[0])])[int(rows[0])]["percentile"] is None
    insert(oa, [(int(rows[m - 1]), "ok", f"W{rows[m - 1]}", 1000, None, ())])
    imp = oa.store.importance([int(rows[0]), int(rows[m - 1])])
    assert imp[int(rows[0])]["percentile"] == pytest.approx(0.5 / m)
    assert imp[int(rows[m - 1])]["percentile"] == pytest.approx((m - 0.5) / m)


def test_percentile_bounds_and_groups_do_not_mix(oa):
    """百分位落在 [0, 1]；不同組別（年 × first_label）互不影響。"""
    key, vals, counts = _key_groups(oa)
    ga, gb = vals[counts >= 35][:2]
    ra = np.flatnonzero(key == ga)[:35]
    rb = np.flatnonzero(key == gb)[:35]
    # 組 a：全部 0；組 b：全部 10**6。若組別混在一起，a 的百分位不會是 0.5。
    insert(oa, [(int(r), "ok", f"W{r}", 0, None, ()) for r in ra] +
               [(int(r), "ok", f"W{r}", 10**6, None, ()) for r in rb])
    complete_groups(oa, np.concatenate([ra, rb]))
    imp = oa.store.importance(np.concatenate([ra[:3], rb[:3]]))
    for v in imp.values():
        assert v["percentile"] == pytest.approx(0.5)
        assert 0.0 <= v["percentile"] <= 1.0


def test_ok_with_null_cited_by_count_is_excluded(oa):
    """ok 但 cited_by_count 為 NULL：不進母體、自己的 percentile 為 None，source 仍是 openalex。"""
    key, vals, counts = _key_groups(oa)
    g = vals[counts >= 32][0]
    rows = np.flatnonzero(key == g)[:32]
    insert(oa, [(int(r), "ok", f"W{r}", i, None, ()) for i, r in enumerate(rows[:30])] +
               [(int(r), "ok", f"W{r}", None, None, ()) for r in rows[30:]])
    complete_groups(oa, rows)
    imp = oa.store.importance([int(rows[0]), int(rows[31])])
    assert imp[int(rows[0])]["percentile"] == pytest.approx(0.5 / 30)   # 母體 30，不是 32
    assert imp[int(rows[31])] == {"cited_by_count": None, "percentile": None,
                                  "openalex_percentile": None, "source": "openalex",
                                  "group_coverage": 1.0}


def test_missing_v1_row_has_no_percentile(oa):
    """v1 缺值（-1）的列不屬於任何組別。小型資料沒有缺值，所以在暫存目錄造一份。"""
    v1 = np.load(oa.dir / "v1_ts.npy")
    r = 0
    v1[r] = -1
    (oa.dir / "v1_ts.npy").unlink()             # 原本是指向小型資料的符號連結，換成暫存副本
    np.save(oa.dir / "v1_ts.npy", v1)
    oa.store.reset_cache()
    insert(oa, [(r, "ok", "Wx", 3, 0.2, ())])
    out = oa.store.importance([r])[r]
    assert out["percentile"] is None and out["cited_by_count"] == 3 and out["source"] == "openalex"


def test_out_of_range_and_weird_inputs_do_not_raise(oa):
    n = len(oa.ids)
    insert(oa, [(0, "ok", "W0", 1, None, ("W1",))])
    con = oa.common.open_rw(oa.db)        # 表裡有超出範圍的 row（例如舊的全量資料表）
    con.execute("INSERT INTO works(row, status, openalex_id, cited_by_count) VALUES (?,?,?,?)",
                (n + 5, "ok", "Wbig", 9))
    con.execute("INSERT INTO works(row, status, openalex_id, cited_by_count) VALUES (?,?,?,?)",
                (-3, "ok", "Wneg", 9))
    con.commit()
    con.close()
    oa.store.reset_cache()
    imp = oa.store.importance(np.array([0, n + 5, -3, n + 100], dtype=np.int32))
    assert set(imp) == {0, n + 5, -3, n + 100}
    assert imp[n + 5]["percentile"] is None and imp[n + 5]["source"] == "openalex"
    assert imp[n + 100]["source"] == "none"
    assert oa.store.importance([]) == {}
    assert oa.store.citation_evidence(0, []) == {}
    assert oa.store.get_work(n + 100) is None
    assert oa.store.coverage([n + 5, n + 100]) == pytest.approx(0.5)
    json.dumps(imp)                       # 契約：可直接 JSON 化（沒有 numpy 型別）
    assert all(type(k) is int for k in imp)


def test_corrupt_db_returns_empty_values(oa):
    oa.db.write_bytes(b"this is not a sqlite database" * 100)
    assert oa.store.get_work(0) is None
    assert oa.store.importance([0])[0]["source"] == "none"
    assert oa.store.citation_evidence(0, [1])[1] == {"cites_seed": None, "cited_by_seed": None}
    assert oa.store.coverage([0]) == 0.0
    assert oa.report.summarize()["attempted"] == 0


def test_missing_npy_keeps_importance_working(oa):
    insert(oa, [(0, "ok", "W0", 4, 0.1, ())])
    (oa.dir / "first_label.npy").unlink()
    oa.store.reset_cache()
    out = oa.store.importance([0])[0]
    assert out == {"cited_by_count": 4, "percentile": None, "openalex_percentile": 0.1,
                   "source": "openalex", "group_coverage": None}


# ---------------- store：引用證據 ----------------

def test_citation_evidence_seed_edge_cases(oa):
    insert(oa, [
        (20, "ok", "W20", 1, None, ()),             # 種子沒有參考文獻 → cited_by_seed 未知
        (21, "ok", "W21", 1, None, ("W20",)),
        (22, "error", None, None, None, ()),
    ])
    ev = oa.store.citation_evidence(20, np.array([21, 21, 20, 22]))
    assert ev[21] == {"cites_seed": True, "cited_by_seed": None}
    assert ev[20] == {"cites_seed": None, "cited_by_seed": None}      # 自己、參考文獻空
    assert ev[22] == {"cites_seed": None, "cited_by_seed": None}
    # 種子是 error → 全部 None
    assert oa.store.citation_evidence(22, [20, 21]) == {
        20: {"cites_seed": None, "cited_by_seed": None},
        21: {"cites_seed": None, "cited_by_seed": None}}


# ---------------- crawler ----------------

def test_out_of_range_rows_make_no_request(oa):
    seen = []

    def handler(request):
        seen.append(request)
        return ok_resp(request)

    n = len(oa.ids)
    stats = run_crawl(oa, [n + 1, 0], handler)
    assert len(seen) == 1 and stats["ok"] == 1


def test_decoding_error_and_redirect_loop_do_not_kill_crawl(oa):
    """非 TransportError 的 httpx.RequestError（解壓失敗、無限轉址）只讓那一筆變 error。"""
    def handler(request):
        aid = aid_of(request)
        if aid == oa.ids[1]:
            raise httpx.DecodingError("bad gzip", request=request)
        if aid == oa.ids[2]:
            raise httpx.TooManyRedirects("loop", request=request)
        return ok_resp(request)

    stats = run_crawl(oa, [0, 1, 2, 3], handler, max_retries=1)
    assert stats["ok"] == 2 and stats["error"] == 2
    assert oa.store.get_work(1)["status"] == "error"


def test_bad_json_bodies_are_errors(oa):
    def handler(request):
        aid = aid_of(request)
        h = {"x-ratelimit-cost-usd": "0"}
        if aid == oa.ids[0]:
            return httpx.Response(200, content=b"<html>", headers=h)
        if aid == oa.ids[1]:
            return httpx.Response(200, json=[1, 2], headers=h)
        if aid == oa.ids[2]:
            return httpx.Response(200, json={"authorships": ["x"], "referenced_works": [5]}, headers=h)
        return ok_resp(request)

    stats = run_crawl(oa, [0, 1, 2, 3], handler)
    assert stats["error"] == 3 and stats["ok"] == 1


def test_negative_limit_fetches_nothing(oa):
    stats = run_crawl(oa, np.arange(5), ok_resp, limit=-1)
    assert stats["done"] == 0 and stats["pending"] == 0


def test_dedupe_keeps_first_occurrence_order(oa):
    order = []

    def handler(request):
        order.append(aid_of(request))
        return ok_resp(request)

    stats = run_crawl(oa, [7, 3, 7, 5, 3], handler, concurrency=1)
    assert order == [oa.ids[7], oa.ids[3], oa.ids[5]]
    assert stats["pending"] == 3 and stats["skipped"] == 0


def test_key_never_in_logs_db_or_errors(oa, caplog):
    """key 不可出現在 log record、進度輸出、統計、資料庫、CostError 訊息。"""
    caplog.set_level(logging.DEBUG)
    lines = []
    n = {"x": 0}

    def handler(request):
        n["x"] += 1
        aid = aid_of(request)
        if aid == oa.ids[0] and n["x"] == 1:
            return httpx.Response(429, headers={"retry-after": "0"})
        if aid == oa.ids[3]:
            return httpx.Response(200, json=work_json(aid), headers={"x-ratelimit-cost-usd": "0.5"})
        return ok_resp(request)

    with pytest.raises(oa.crawler.CostError) as ei:
        run_crawl(oa, [0, 1, 2, 3], handler, api_key=FAKE_KEY, concurrency=1,
                  progress_every=1, log=lines.append)
    assert FAKE_KEY not in str(ei.value)
    assert not any(FAKE_KEY in line for line in lines)
    assert not any(FAKE_KEY in r.getMessage() for r in caplog.records)
    assert FAKE_KEY.encode() not in oa.db.read_bytes()
    wal = oa.db.with_name(oa.db.name + "-wal")
    assert not wal.exists() or FAKE_KEY.encode() not in wal.read_bytes()


def test_404_without_cost_header_counts_as_missing(oa):
    def handler(request):
        return httpx.Response(404)

    with pytest.raises(oa.crawler.CostError, match="missing"):
        run_crawl(oa, np.arange(4), handler, max_missing_cost_header=1, concurrency=1)


def test_unparsable_cost_header_aborts(oa):
    def handler(request):
        return httpx.Response(200, json=work_json(aid_of(request)),
                              headers={"x-ratelimit-cost-usd": "free"})

    with pytest.raises(oa.crawler.CostError, match="unparsable"):
        run_crawl(oa, [0], handler)


# ---------------- report ----------------

def test_report_counts_with_duplicate_rows_and_empty_refs(oa):
    insert(oa, [(0, "ok", "W0", 1, None, ()), (1, "ok", "W1", 2, 0.3, ("W0",)),
                (2, "not_found", None, None, None, ())])
    con = oa.common.open_rw(oa.db)        # refs_json 為 NULL 也算空
    con.execute("INSERT INTO works(row, status, openalex_id, cited_by_count, refs_json, doi, type) "
                "VALUES (3,'ok','W3',5,NULL,'10.1000/xyz','article')")
    con.commit()
    con.close()
    rep = oa.report.summarize(np.array([0, 0, 1, 2, 3, 9]))
    assert rep["population"] == 5 and rep["attempted"] == 4 and rep["not_attempted"] == 1
    assert rep["status"] == {"ok": 3, "not_found": 1}
    assert rep["ok_with_empty_refs"] == pytest.approx(round(2 / 3, 4))
    assert rep["doi_kind"] == {"none": 2, "published": 1}
    assert rep["type"] == {"null": 2, "article": 1}
    empty = oa.report.summarize(np.array([], dtype=np.int64))
    assert empty["population"] == 0 and empty["coverage_ok"] is None


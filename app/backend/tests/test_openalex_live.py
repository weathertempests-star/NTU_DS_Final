"""batch2 C3：百分位保護（group_coverage）、類別覆蓋率、依需求補抓（live.py）與 /openalex/* 端點。

全部用小型資料 + 暫存 SQLite + httpx.MockTransport；autouse fixture 擋掉對外連線。
執行：python -m pytest app/backend/tests/test_openalex_live.py -q
"""
import asyncio
import json
import logging
import math
import socket
import sqlite3
import threading
import time

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.backend.tests.test_openalex import (FAKE_KEY, SMALL_CACHE, SMALL_DATA, aid_of,  # noqa: F401
                                             complete_groups, insert, oa, work_json)

LOOPBACK = ("127.0.0.1", "::1")   # Windows 的 asyncio 事件迴圈用本機 socketpair 建立自我管道
FREE = {"x-ratelimit-cost-usd": "0"}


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


class Handler:
    """記錄請求的 MockTransport handler。respond(request, aid) 回 httpx.Response（可為 async）。"""

    def __init__(self, respond=None):
        self.seen: list[httpx.Request] = []
        self.respond = respond or (lambda request, aid: ok(request))

    def __call__(self, request):
        self.seen.append(request)
        return self.respond(request, aid_of(request))

    @property
    def aids(self) -> list[str]:
        return [aid_of(r) for r in self.seen]


def ok(request, **kw):
    return httpx.Response(200, json=work_json(aid_of(request), **kw), headers=FREE)


@pytest.fixture
def lv(oa, monkeypatch):
    """live 模組：快速限速、不退避、注入 MockTransport（用 lv.handler 換回應）。"""
    from app.backend.openalex import live
    monkeypatch.setattr(oa.config, "DEMO_OFFLINE", False)
    monkeypatch.setattr(oa.config, "OPENALEX_API_KEY", FAKE_KEY)
    monkeypatch.setattr(oa.config, "OPENALEX_MAILTO", "x@example.org")
    monkeypatch.setattr(live, "LIVE_RPS", 1000.0)
    monkeypatch.setattr(live, "LIVE_BACKOFF_S", 0.0)
    live.reset()
    h = Handler()
    monkeypatch.setattr(live, "TRANSPORT", httpx.MockTransport(lambda req: h(req)))
    oa.live = live
    oa.handler = h
    oa.enrich = lambda rows, seed=None: live.enrich(rows, seed, lambda r: oa.ids[r])
    yield oa
    live.reset()


def _group_of_size(oa, lo, hi, *, mod=None):
    """總篇數在 [lo, hi] 的一個「v1 年 × first_label」組的所有列。"""
    key = oa.store._group_keys()
    vals, counts = np.unique(key[key >= 0], return_counts=True)
    ok_ = (counts >= lo) & (counts <= hi)
    if mod is not None:
        ok_ &= counts % mod == 0
    if not ok_.any():
        pytest.skip(f"no group of size [{lo}, {hi}] in small data")
    return np.flatnonzero(key == vals[ok_][0])


# ---------------- 契約常數 ----------------

def test_contract_limits():
    from app.backend.openalex import live, store
    assert store.COVERAGE_MIN == 0.9 and store.MIN_POPULATION == 30
    assert store.BUSY_TIMEOUT_MS >= 10_000 and live.BUSY_TIMEOUT_S >= 10
    assert live.LIVE_RPS <= 5 and live.LIVE_TIMEOUT_S <= 15 and live.MAX_ROWS == 60


# ---------------- 百分位保護 ----------------

def test_percentile_requires_group_coverage(oa):
    rows = _group_of_size(oa, 40, 60)
    t = len(rows)
    k = math.ceil(0.9 * t) - 1                      # k / t < 0.9，且母體 k ≥ 30
    insert(oa, [(int(r), "ok", f"W{r}", i, None, ()) for i, r in enumerate(rows[:k])])
    top = int(rows[k - 1])
    imp = oa.store.importance([top])[top]
    assert imp["percentile"] is None and imp["cited_by_count"] == k - 1
    assert imp["group_coverage"] == pytest.approx(round(k / t, 4)) and imp["group_coverage"] < 0.9

    insert(oa, [(int(rows[k]), "error", None, None, None, ())])          # error 不算抓到
    assert oa.store.importance([top])[top]["percentile"] is None

    insert(oa, [(int(rows[k]), "not_found", None, None, None, ())])      # not_found 算覆蓋、不進母體
    imp = oa.store.importance([top])[top]
    assert imp["group_coverage"] == pytest.approx(round((k + 1) / t, 4))
    assert imp["group_coverage"] >= 0.9
    assert imp["percentile"] == pytest.approx((k - 0.5) / k)


def test_group_coverage_exact_threshold(oa):
    rows = _group_of_size(oa, 40, 200, mod=10)
    t = len(rows)
    need = t * 9 // 10                              # 剛好 0.9
    insert(oa, [(int(r), "ok", f"W{r}", i, None, ()) for i, r in enumerate(rows[:need - 1])])
    r0 = int(rows[0])
    assert oa.store.importance([r0])[r0]["percentile"] is None
    insert(oa, [(int(rows[need - 1]), "ok", f"W{rows[need - 1]}", 10**6, None, ())])
    imp = oa.store.importance([r0])[r0]
    assert imp["group_coverage"] == 0.9 and imp["percentile"] == pytest.approx(0.5 / need)


def test_population_rule_still_applies_with_full_coverage(oa):
    rows = _group_of_size(oa, 5, 29)
    insert(oa, [(int(r), "ok", f"W{r}", i, None, ()) for i, r in enumerate(rows)])
    imp = oa.store.importance([int(rows[0])])[int(rows[0])]
    assert imp["group_coverage"] == 1.0 and imp["percentile"] is None


def test_none_rows_keep_four_keys_and_json(oa):
    insert(oa, [(0, "ok", "W0", 3, 0.4, ())])
    imp = oa.store.importance([0, 1])
    assert imp[1] == {"cited_by_count": None, "percentile": None, "openalex_percentile": None,
                      "source": "none"}
    assert set(imp[0]) == {"cited_by_count", "percentile", "openalex_percentile", "source",
                           "group_coverage"}
    assert 0.0 < imp[0]["group_coverage"] <= 1.0
    json.dumps(imp, allow_nan=False)


def test_snapshot_refresh_sync_and_background(oa, monkeypatch):
    rows = _group_of_size(oa, 40, 60)
    insert(oa, [(int(r), "ok", f"W{r}", i, None, ()) for i, r in enumerate(rows[:30])])
    r0 = int(rows[0])
    before = oa.store.importance([r0])[r0]["group_coverage"]
    con = oa.common.open_rw(oa.db)
    con.executemany("INSERT INTO works(row, status) VALUES (?, 'not_found')", [(int(r),) for r in rows[30:]])
    con.commit()
    con.close()
    assert oa.store.importance([r0])[r0]["group_coverage"] == before      # REFRESH_SECONDS 內沿用快照

    monkeypatch.setattr(oa.store, "BACKGROUND_REFRESH", True)
    oa.store._groups["built"] = -1e9
    assert oa.store.importance([r0])[r0]["group_coverage"] == before      # 先回舊快照
    oa.store._wait_refresh()
    imp = oa.store.importance([r0])[r0]
    assert imp["group_coverage"] == 1.0 and imp["percentile"] == pytest.approx(0.5 / 30)


def test_reset_discards_stale_background_build(oa, monkeypatch):
    insert(oa, [(0, "ok", "W0", 1, None, ())])
    oa.store.importance([0])
    monkeypatch.setattr(oa.store, "BACKGROUND_REFRESH", True)
    monkeypatch.setattr(oa.store, "_build_snapshot",
                        lambda *a: (time.sleep(0.3), oa.store._empty_snapshot(None))[1])
    oa.store._groups.update(built=-1e9, sig=None)
    oa.store.importance([0])
    t = oa.store._groups["thread"]
    oa.store.reset_cache()
    t.join(5)
    assert "snap" not in oa.store._groups


# ---------------- 類別覆蓋率 ----------------

def test_label_coverage_counts(oa):
    cl = oa.common.load_label_rows("cs.CL", oa.dir)
    assert oa.store.label_coverage(["cs.CL"]) == {
        "cs.CL": {"total": len(cl), "fetched": 0, "ok": 0, "coverage": 0.0}}     # 沒有資料庫
    insert(oa, [(int(r), "ok", f"W{r}", 1, None, ()) for r in cl[:10]] +
               [(int(r), "not_found", None, None, None, ()) for r in cl[10:13]] +
               [(int(r), "error", None, None, None, ()) for r in cl[13:20]])
    out = oa.store.label_coverage(["cs.CL", "no.such", "cs.CL"])
    assert list(out) == ["cs.CL"]
    assert out["cs.CL"] == {"total": len(cl), "fetched": 13, "ok": 10,
                            "coverage": round(13 / len(cl), 4)}
    assert oa.store.label_coverage([]) == {}


def test_label_coverage_is_any_label(oa):
    cl = oa.common.load_label_rows("cs.CL", oa.dir)
    lg = oa.common.load_label_rows("cs.LG", oa.dir)
    both = np.intersect1d(cl, lg)[:5]
    assert len(both) == 5
    insert(oa, [(int(r), "ok", f"W{r}", 1, None, ()) for r in both])
    out = oa.store.label_coverage(["cs.CL", "cs.LG"])
    assert out["cs.CL"]["ok"] == 5 and out["cs.LG"]["ok"] == 5


def test_statuses(oa):
    assert oa.store.statuses([0, 1]) == {}                     # 沒有檔案
    oa.common.open_rw(oa.db).close()
    assert oa.store.statuses([0]) == {}
    insert(oa, [(0, "ok", "W0", 1, None, ()), (1, "error", None, None, None, ())])
    assert oa.store.statuses(np.array([0, 1, 2, 0])) == {0: "ok", 1: "error"}
    assert oa.store.statuses([]) == {}
    oa.db.write_bytes(b"not a database" * 100)
    for p in (oa.db.with_name(oa.db.name + "-wal"), oa.db.with_name(oa.db.name + "-shm")):
        p.unlink(missing_ok=True)
    assert oa.store.statuses([0]) is None                      # 讀取失敗與「沒有紀錄」要分得開


# ---------------- live：補抓 ----------------

def test_enrich_fetches_only_missing_and_error_rows(lv):
    insert(lv, [(0, "ok", "W0", 7, 0.3, ()), (1, "not_found", None, None, None, ()),
                (2, "error", None, None, None, ())])
    fetched_at0 = lv.store.get_work(0)["fetched_at"]
    out = lv.enrich([0, 1, 2, 3, 3], seed=4)
    assert sorted(lv.handler.aids) == sorted([lv.ids[2], lv.ids[3], lv.ids[4]])
    q = lv.handler.seen[0].url.params
    assert q["api_key"] == FAKE_KEY and q["mailto"] == "x@example.org" and "referenced_works" in q["select"]
    assert all("/works/doi:10.48550/arXiv." in r.url.path for r in lv.handler.seen)
    assert not any("/works/arxiv:" in str(r.url) for r in lv.handler.seen)
    assert out["fetched"] == 3 and out["offline"] is False
    assert set(out["importance"]) == {"0", "1", "2", "3"}
    assert out["importance"]["0"]["cited_by_count"] == 7                  # 既有的 ok 不重抓、不覆蓋
    assert out["importance"]["3"]["source"] == "openalex" and out["importance"]["1"]["source"] == "none"
    assert lv.store.get_work(0)["fetched_at"] == fetched_at0
    assert lv.store.statuses([2, 3, 4]) == {2: "ok", 3: "ok", 4: "ok"}
    assert lv.store.get_work(4)["arxiv_id"] == lv.ids[4] and lv.store.get_work(4)["fetched_at"]
    json.dumps(out, allow_nan=False)


def test_enrich_seed_first_and_evidence(lv, monkeypatch):
    monkeypatch.setattr(lv.live, "LIVE_CONCURRENCY", 1)
    seed_wid = {}

    def respond(request, aid):
        if aid == lv.ids[9]:
            body = work_json(aid, refs=("W1",))
            seed_wid["id"] = body["id"].rsplit("/", 1)[1]
            return httpx.Response(200, json=body, headers=FREE)
        return httpx.Response(200, json=work_json(aid, refs=(seed_wid["id"],)), headers=FREE)

    lv.handler.respond = respond
    out = lv.enrich([5, 6], seed=9)
    assert lv.handler.aids == [lv.ids[9], lv.ids[5], lv.ids[6]]          # 種子先查
    assert out["evidence"]["5"] == {"cites_seed": True, "cited_by_seed": False}
    assert set(out["evidence"]) == {"5", "6"} and "9" not in out["importance"]
    assert lv.enrich([5])["evidence"] is None                             # 沒有 seed_row


def test_enrich_writes_ok_and_not_found_only(lv):
    def respond(request, aid):
        if aid == lv.ids[1]:
            return httpx.Response(404, headers=FREE)
        if aid == lv.ids[2]:
            return httpx.Response(500)
        return ok(request)

    lv.handler.respond = respond
    out = lv.enrich([0, 1, 2])
    assert out["fetched"] == 2
    assert lv.store.statuses([0, 1, 2]) == {0: "ok", 1: "not_found"}      # error 不寫入
    assert lv.handler.aids.count(lv.ids[2]) == 1 + lv.live.LIVE_MAX_RETRIES


def test_write_never_downgrades_existing_rows(lv):
    insert(lv, [(0, "ok", "W0", 99, None, ()), (1, "not_found", None, None, None, ()),
                (2, "error", None, None, None, ())])
    fields = lv.crawler.parse_work(work_json(lv.ids[0], cbc=1))
    n = lv.live.write_results({0: ("not_found", None), 1: ("ok", fields), 2: ("ok", fields),
                               3: ("error", None)}, {r: lv.ids[r] for r in range(4)})
    assert n == 1                                                         # 只有 error 那列被更新
    assert lv.store.get_work(0)["cited_by_count"] == 99
    assert lv.store.get_work(1)["status"] == "not_found"
    assert lv.store.get_work(2)["status"] == "ok" and lv.store.get_work(2)["cited_by_count"] == 1
    assert lv.store.get_work(3) is None


def test_write_creates_db_when_missing(lv):
    assert not lv.db.exists()
    out = lv.enrich([0, 1])
    assert out["fetched"] == 2 and lv.store.statuses([0, 1]) == {0: "ok", 1: "ok"}
    con = sqlite3.connect(lv.db)
    assert con.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    con.close()


def test_paid_response_stops_and_disables_live(lv, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(lv.live, "LIVE_CONCURRENCY", 1)

    def respond(request, aid):
        if aid == lv.ids[3]:
            return httpx.Response(200, json=work_json(aid), headers={"x-ratelimit-cost-usd": "0.001"})
        return ok(request)

    lv.handler.respond = respond
    out = lv.enrich([0, 1, 2, 3, 4, 5])
    assert lv.handler.aids == [lv.ids[r] for r in range(4)]               # 立刻停止
    assert out["fetched"] == 3 and out["offline"] is True
    assert lv.store.statuses(range(6)) == {0: "ok", 1: "ok", 2: "ok"}     # 付費那筆不寫入
    st = lv.live.status()
    assert st["enabled"] is False and "cost" in st["disabled_reason"]
    assert any(r.levelno == logging.ERROR and "disabled" in r.getMessage() for r in caplog.records)
    out = lv.enrich([4, 5])                                               # 本行程停用：不再連網
    assert len(lv.handler.seen) == 4 and out["offline"] is True and out["fetched"] == 0
    assert not any(FAKE_KEY in r.getMessage() for r in caplog.records)


def test_missing_cost_header_budget_is_process_wide(lv, monkeypatch):
    monkeypatch.setattr(lv.live, "LIVE_CONCURRENCY", 1)
    lv.handler.respond = lambda request, aid: httpx.Response(200, json=work_json(aid))
    budget = lv.live.MAX_MISSING_COST_HEADER
    out = lv.enrich(list(range(budget)))                  # 剛好用完額度，仍可用
    assert out["fetched"] == budget and lv.live.status()["enabled"]
    out = lv.enrich([budget, budget + 1])
    assert out["fetched"] == 0 and out["offline"] is True
    assert "missing" in lv.live.status()["disabled_reason"]


def _run_in_thread(fn):
    """在另一個執行緒跑 fn（模擬另一個同時進行的 enrich 請求）；回傳 (thread, 結果 dict)。"""
    out = {}
    t = threading.Thread(target=lambda: out.update(res=fn()), daemon=True)
    t.start()
    return t, out


def test_cost_stop_reaches_concurrent_batches(lv, monkeypatch):
    """一批遇到花費 > 0 停用後，另一個同時進行的批次不再送出請求（不必等它的佇列跑完或逾時）。"""
    monkeypatch.setattr(lv.live, "LIVE_CONCURRENCY", 1)
    other = list(range(20, 40))
    other_ids = {lv.ids[r] for r in other}
    paid_at = {}

    async def respond(request, aid):
        if aid == lv.ids[3]:
            paid_at["n"] = len(lv.handler.seen)
            return httpx.Response(200, json=work_json(aid), headers={"x-ratelimit-cost-usd": "0.001"})
        await asyncio.sleep(0.03)
        return ok(request)

    lv.handler.respond = respond
    t, res = _run_in_thread(lambda: lv.enrich(other))
    deadline = time.monotonic() + 5
    while sum(a in other_ids for a in lv.handler.aids) < 2 and time.monotonic() < deadline:
        time.sleep(0.005)
    lv.enrich([3])                                    # 這批觸發停用
    t.join(10)
    assert not t.is_alive() and "cost" in lv.live.status()["disabled_reason"]
    after = [a for a in lv.handler.aids[paid_at["n"]:] if a in other_ids]
    assert len(after) <= 1                            # 最多一筆在停用前已經送出
    assert sum(a in other_ids for a in lv.handler.aids) < len(other)
    assert res["res"]["offline"] is True


def test_missing_cost_header_budget_shared_by_concurrent_batches(lv, monkeypatch):
    """兩批同時開始時不能各拿一份額度：合計接受的缺標頭回應不超過 MAX_MISSING_COST_HEADER。"""
    monkeypatch.setattr(lv.live, "LIVE_CONCURRENCY", 1)
    budget = lv.live.MAX_MISSING_COST_HEADER
    start = threading.Barrier(2)

    async def respond(request, aid):
        await asyncio.sleep(0.03)
        return httpx.Response(200, json=work_json(aid))      # 沒有費用標頭

    lv.handler.respond = respond

    def batch(rows):
        start.wait(5)
        return lv.enrich(rows)

    t, res = _run_in_thread(lambda: batch(list(range(10, 10 + budget))))
    mine = batch(list(range(20, 20 + budget)))
    t.join(10)
    assert mine["fetched"] + res["res"]["fetched"] <= budget
    assert len(lv.store.statuses(range(10, 30))) <= budget
    assert "missing" in lv.live.status()["disabled_reason"]


def test_first_snapshot_overlaps_network(lv, monkeypatch):
    """第一次建百分位快照和網路階段同時進行，不疊加在回應時間上。"""
    insert(lv, [(0, "ok", "W0", 5, None, ())])
    real = lv.store._build_snapshot

    def slow_build(*a, **k):
        time.sleep(0.6)
        return real(*a, **k)

    async def respond(request, aid):
        await asyncio.sleep(0.6)
        return ok(request)

    monkeypatch.setattr(lv.store, "_build_snapshot", slow_build)
    lv.handler.respond = respond
    t = time.monotonic()
    out = lv.enrich([0, 1])
    elapsed = time.monotonic() - t
    assert out["fetched"] == 1 and out["importance"]["1"]["source"] == "openalex"
    assert "group_coverage" in out["importance"]["0"]
    assert elapsed < 1.05                             # 依序做要 ≥ 1.2 秒
    assert not any(th.name == "openalex-warm" for th in threading.enumerate())


def test_demo_offline_makes_no_request(lv, monkeypatch):
    insert(lv, [(0, "ok", "W0", 5, None, ())])
    monkeypatch.setattr(lv.config, "DEMO_OFFLINE", True)
    out = lv.enrich([0, 1], seed=2)
    assert lv.handler.seen == [] and out["offline"] is True and out["fetched"] == 0
    assert out["importance"]["0"]["cited_by_count"] == 5 and out["importance"]["1"]["source"] == "none"
    assert out["evidence"] == {"0": {"cites_seed": None, "cited_by_seed": None},
                               "1": {"cites_seed": None, "cited_by_seed": None}}


def test_unexpected_lookup_error_returns_existing_data(lv, monkeypatch, caplog):
    insert(lv, [(0, "ok", "W0", 5, None, ())])

    def broken(todo, timeout=None):
        raise RuntimeError(f"boom with {FAKE_KEY}")

    monkeypatch.setattr(lv.live, "fetch", broken)
    out = lv.enrich([0, 1])
    assert out["fetched"] == 0 and out["importance"]["0"]["cited_by_count"] == 5
    assert not lv.live._state["inflight"]
    assert not any(FAKE_KEY in r.getMessage() for r in caplog.records)


def test_no_network_is_offline_and_cools_down(lv):
    def respond(request, aid):
        raise httpx.ConnectError(f"no route {request.url}")

    lv.handler.respond = respond
    t = time.monotonic()
    out = lv.enrich(list(range(20)))
    assert time.monotonic() - t < 3
    assert out["offline"] is True and out["fetched"] == 0
    assert len(lv.handler.seen) <= lv.live.LIVE_CONCURRENCY * (1 + lv.live.LIVE_MAX_RETRIES)
    n = len(lv.handler.seen)
    assert lv.enrich([0])["offline"] is True and len(lv.handler.seen) == n   # 冷卻中不查
    lv.live._state["net_down_until"] = 0.0
    lv.handler.respond = lambda request, aid: ok(request)
    out = lv.enrich([0])
    assert out["offline"] is False and out["fetched"] == 1


def test_overall_timeout_keeps_finished_rows(lv, monkeypatch):
    monkeypatch.setattr(lv.live, "LIVE_TIMEOUT_S", 0.5)

    async def slow(request, aid):
        if aid == lv.ids[1]:
            await asyncio.sleep(5)
        return ok(request)

    lv.handler.respond = slow
    t = time.monotonic()
    out = lv.enrich([0, 1, 2])
    assert time.monotonic() - t < 3
    assert out["fetched"] == 2 and out["offline"] is False
    assert lv.store.statuses([0, 1, 2]) == {0: "ok", 2: "ok"}


def test_inflight_rows_are_not_fetched_twice(lv):
    lv.live._state["inflight"].add(1)
    out = lv.enrich([0, 1])
    assert lv.handler.aids == [lv.ids[0]] and out["fetched"] == 1


def test_shared_limiter_spacing_across_threads():
    from app.backend.openalex.live import SharedLimiter
    lim = SharedLimiter(50)

    def go():
        async def run():
            for _ in range(6):
                await lim.acquire()
        asyncio.run(run())

    t = time.monotonic()
    th = [threading.Thread(target=go) for _ in range(2)]
    for x in th:
        x.start()
    for x in th:
        x.join()
    assert time.monotonic() - t >= 0.2        # 12 次、間隔 20 ms → 至少 220 ms（留誤差）


# ---------------- SQLite 併發（背景爬蟲同時在寫） ----------------

def _hold_write_lock(db):
    con = sqlite3.connect(db, isolation_level=None, check_same_thread=False)
    con.execute("BEGIN IMMEDIATE")
    con.execute("INSERT OR REPLACE INTO works(row, status) VALUES (777, 'ok')")
    return con


def test_write_waits_for_crawler_lock(lv):
    insert(lv, [(0, "ok", "W0", 1, None, ())])
    holder = _hold_write_lock(lv.db)
    timer = threading.Timer(0.5, lambda: holder.execute("COMMIT"))
    timer.start()
    t = time.monotonic()
    fields = lv.crawler.parse_work(work_json(lv.ids[5]))
    n = lv.live.write_results({5: ("ok", fields)}, {5: lv.ids[5]})
    elapsed = time.monotonic() - t
    timer.join()
    holder.close()
    assert n == 1 and elapsed >= 0.4
    assert lv.store.statuses([5, 777]) == {5: "ok", 777: "ok"}


def test_write_lock_timeout_is_graceful(lv, monkeypatch, caplog):
    insert(lv, [(0, "ok", "W0", 1, None, ())])
    monkeypatch.setattr(lv.live, "BUSY_TIMEOUT_S", 0.3)
    holder = _hold_write_lock(lv.db)
    try:
        out = lv.enrich([0, 1, 2])
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    assert out["fetched"] == 0 and out["importance"]["0"]["cited_by_count"] == 1
    assert out["importance"]["1"]["source"] == "none"
    assert any("write of 2 rows failed" in r.getMessage() for r in caplog.records)


def test_reads_do_not_block_on_writer(lv):
    insert(lv, [(0, "ok", "W0", 1, None, ())])
    holder = _hold_write_lock(lv.db)
    try:
        t = time.monotonic()
        assert lv.store.statuses([0, 777]) == {0: "ok"}                   # 看不到未提交的列
        assert lv.store.importance([0])[0]["source"] == "openalex"
        assert lv.store.label_coverage(["cs.CL"])["cs.CL"]["total"] > 0
        assert time.monotonic() - t < 2
    finally:
        holder.execute("ROLLBACK")
        holder.close()


# ---------------- 端點 ----------------

@pytest.fixture
def client(lv):
    from app.backend.data.store import DataStore, get_store
    from app.backend.main import app
    ds = DataStore(data_dir=SMALL_DATA, cache_dir=SMALL_CACHE, load_vectors=False)
    app.dependency_overrides[get_store] = lambda: ds
    try:
        yield TestClient(app), ds
    finally:
        app.dependency_overrides.pop(get_store, None)
        ds.close()


def test_api_coverage(client, lv):
    c, _ = client
    cl = lv.common.load_label_rows("cs.CL", lv.dir)
    insert(lv, [(int(r), "ok", f"W{r}", 1, None, ()) for r in cl[:4]])
    r = c.get("/api/openalex/coverage", params={"labels": "cs.CL, no.such,cs.CL"})
    assert r.status_code == 200
    assert r.json() == {"labels": {"cs.CL": {"total": len(cl), "fetched": 4, "ok": 4,
                                             "coverage": round(4 / len(cl), 4)}}}
    assert c.get("/api/openalex/coverage").json() == {"labels": {}}
    assert c.get("/api/openalex/coverage", params={"labels": "no.such"}).json() == {"labels": {}}


def test_api_enrich(client, lv):
    c, ds = client
    r = c.post("/api/openalex/enrich", json={"rows": [3, 4], "seed_row": 5})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"importance", "evidence", "fetched", "offline"}
    assert body["fetched"] == 3 and body["offline"] is False
    assert set(body["importance"]) == {"3", "4"} and set(body["evidence"]) == {"3", "4"}
    assert body["importance"]["3"]["source"] == "openalex" and "group_coverage" in body["importance"]["3"]
    r = c.post("/api/openalex/enrich", json={"rows": [3]})
    assert r.status_code == 200 and r.json()["evidence"] is None and r.json()["fetched"] == 0


def test_api_enrich_validation(client, lv):
    c, ds = client
    assert c.post("/api/openalex/enrich", json={"rows": []}).status_code == 422
    assert c.post("/api/openalex/enrich", json={"rows": list(range(61))}).status_code == 422
    assert c.post("/api/openalex/enrich", json={"rows": list(range(60))}).status_code == 200
    assert c.post("/api/openalex/enrich", json={"rows": [ds.n]}).status_code == 404
    assert c.post("/api/openalex/enrich", json={"rows": [-1]}).status_code == 404
    assert c.post("/api/openalex/enrich", json={"rows": [0], "seed_row": ds.n + 3}).status_code == 404
    assert c.post("/api/openalex/enrich", json={}).status_code == 422


def test_api_enrich_offline(client, lv, monkeypatch):
    c, _ = client
    monkeypatch.setattr(lv.config, "DEMO_OFFLINE", True)
    r = c.post("/api/openalex/enrich", json={"rows": [3], "seed_row": None})
    assert r.status_code == 200 and r.json()["offline"] is True and lv.handler.seen == []
